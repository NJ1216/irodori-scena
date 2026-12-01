//! Windows installation through the Tauri updater plugin: the check, then a
//! download kept in memory, then an install that hands over to the installer.

use super::{
    after_failed_install, downloaded_for, fetch_latest_release, is_newer, stop_before_exit,
    AppUpdateInfo, Downloaded, FailedInstall, UpdateProgress, CHECK_TIMEOUT, DOWNLOAD_TIMEOUT,
};
use std::sync::atomic::AtomicBool;
use std::sync::Mutex;
use tauri_plugin_updater::{Update, UpdaterExt};

/// The version the last check offered; download and install refuse anything else.
static OFFERED_VERSION: Mutex<Option<String>> = Mutex::new(None);
/// The verified installer of the offered version, waiting for install.
static DOWNLOADED: Mutex<Option<Downloaded<Update>>> = Mutex::new(None);
/// Set by the updater right before it launches the installer and stops the API.
static STOPPED: AtomicBool = AtomicBool::new(false);

const DEVELOPMENT_BUILD: &str = "開発版ではアプリ内更新を利用できません。";

/// The updater's `latest.json` decides availability; the REST release only
/// supplies the page and notes, which are dropped if its tag disagrees.
pub(super) async fn check_release(
    app: &tauri::AppHandle,
    current_version: &str,
) -> Result<Option<AppUpdateInfo>, String> {
    let updater = app
        .updater_builder()
        .timeout(CHECK_TIMEOUT)
        .build()
        .map_err(|error| error.to_string())?;
    let Some(update) = updater.check().await.map_err(|error| error.to_string())? else {
        return Ok(None);
    };
    if !is_newer(current_version, &update.version) {
        return Ok(None);
    }
    let (release_url, notes) = match fetch_latest_release(current_version).await {
        Ok(release) if release.version == update.version => (release.html_url, release.body),
        Ok(_) => (release_page(&update.version), String::new()),
        Err(error) => {
            eprintln!("App update release notes unavailable: {error}");
            (release_page(&update.version), String::new())
        }
    };
    *OFFERED_VERSION.lock().map_err(|error| error.to_string())? = Some(update.version.clone());
    Ok(Some(AppUpdateInfo {
        current_version: current_version.to_owned(),
        latest_version: update.version,
        release_url,
        notes,
        installable: true,
    }))
}

fn release_page(version: &str) -> String {
    format!("https://github.com/NJ1216/irodori-scena/releases/tag/v{version}")
}

fn offered_version() -> Result<Option<String>, String> {
    Ok(OFFERED_VERSION
        .lock()
        .map_err(|error| error.to_string())?
        .clone())
}

pub(super) async fn download(
    app: tauri::AppHandle,
    on_progress: tauri::ipc::Channel<UpdateProgress>,
) -> Result<(), String> {
    if cfg!(debug_assertions) {
        return Err(DEVELOPMENT_BUILD.to_owned());
    }
    let offered = offered_version()?.ok_or_else(|| "更新の確認が済んでいません。".to_owned())?;
    let already_kept = {
        let kept = DOWNLOADED.lock().map_err(|error| error.to_string())?;
        downloaded_for(kept.as_ref(), Some(offered.as_str())).is_ok()
    };
    if already_kept {
        return Ok(());
    }
    let exit_app = app.clone();
    let updater = app
        .updater_builder()
        .timeout(CHECK_TIMEOUT)
        .on_before_exit(move || {
            stop_before_exit(&STOPPED, || {
                crate::stop_api(&exit_app);
                exit_app.cleanup_before_exit();
            })
        })
        .build()
        .map_err(|error| error.to_string())?;
    let mut update = updater
        .check()
        .await
        .map_err(|error| error.to_string())?
        .filter(|update| update.version == offered)
        .ok_or_else(|| "提示した版を取得できませんでした。".to_owned())?;
    update.timeout = Some(DOWNLOAD_TIMEOUT);
    let mut downloaded: u64 = 0;
    let bytes = update
        .download(
            |chunk, total| {
                downloaded += chunk as u64;
                let _ = on_progress.send(UpdateProgress { downloaded, total });
            },
            || {},
        )
        .await
        .map_err(|error| error.to_string())?;
    *DOWNLOADED.lock().map_err(|error| error.to_string())? = Some(Downloaded {
        version: offered,
        update,
        bytes,
    });
    Ok(())
}

pub(super) fn install(app: tauri::AppHandle) -> Result<(), String> {
    if cfg!(debug_assertions) {
        return Err(DEVELOPMENT_BUILD.to_owned());
    }
    let offered = offered_version()?;
    let kept = DOWNLOADED.lock().map_err(|error| error.to_string())?;
    let downloaded = downloaded_for(kept.as_ref(), offered.as_deref())?;
    match downloaded.update.install(&downloaded.bytes) {
        Ok(()) => Ok(()),
        Err(error) => match after_failed_install(&STOPPED, error.to_string()) {
            FailedInstall::Restart => app.restart(),
            FailedInstall::Report(message) => Err(message),
        },
    }
}
