//! Startup update check against the public GitHub latest release and, on
//! Windows, signed installation through the Tauri updater plugin. Download and
//! install are separate steps so the app can re-check that it may stop.

use serde::{Deserialize, Serialize};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

const LATEST_RELEASE_API: &str =
    "https://api.github.com/repos/NJ1216/irodori-scena/releases/latest";
const REQUEST_TIMEOUT: Duration = Duration::from_secs(10);
/// The updater's own manifest check; a stalled connection must not freeze the dialog.
#[cfg_attr(not(windows), allow(dead_code))]
const CHECK_TIMEOUT: Duration = Duration::from_secs(20);
/// Generous for a slow line, but a stalled download still ends in the error copy.
#[cfg_attr(not(windows), allow(dead_code))]
const DOWNLOAD_TIMEOUT: Duration = Duration::from_secs(15 * 60);

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AppUpdateInfo {
    current_version: String,
    latest_version: String,
    release_url: String,
    notes: String,
    installable: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct UpdateProgress {
    downloaded: u64,
    total: Option<u64>,
}

#[derive(Debug, PartialEq, Eq)]
struct LatestRelease {
    version: String,
    body: String,
    html_url: String,
}

#[derive(Deserialize)]
struct GitHubRelease {
    tag_name: String,
    #[serde(default)]
    body: Option<String>,
    html_url: String,
    #[serde(default)]
    draft: bool,
    #[serde(default)]
    prerelease: bool,
}

/// Reads GitHub's `releases/latest` response; drafts, prereleases and
/// anything malformed yield `None`.
fn parse_latest_release(json: &str) -> Option<LatestRelease> {
    let release: GitHubRelease = serde_json::from_str(json).ok()?;
    if release.draft || release.prerelease {
        return None;
    }
    let version = release.tag_name.trim();
    let version = version.strip_prefix('v').unwrap_or(version);
    if version.is_empty() {
        return None;
    }
    Some(LatestRelease {
        version: version.to_owned(),
        body: release.body.unwrap_or_default(),
        html_url: release.html_url,
    })
}

/// SemVer precedence, the same rule the Tauri updater applies.
fn is_newer(current: &str, latest: &str) -> bool {
    match (
        semver::Version::parse(current),
        semver::Version::parse(latest),
    ) {
        (Ok(current), Ok(latest)) => latest > current,
        _ => false,
    }
}

async fn fetch_latest_release(current_version: &str) -> Result<LatestRelease, String> {
    let client = reqwest::Client::builder()
        .timeout(REQUEST_TIMEOUT)
        .user_agent(format!("irodori-SCENA/{current_version}"))
        .build()
        .map_err(|error| error.to_string())?;
    let body = client
        .get(LATEST_RELEASE_API)
        .header(reqwest::header::ACCEPT, "application/vnd.github+json")
        .send()
        .await
        .map_err(|error| error.to_string())?
        .error_for_status()
        .map_err(|error| error.to_string())?
        .text()
        .await
        .map_err(|error| error.to_string())?;
    parse_latest_release(&body).ok_or_else(|| "unusable latest release response".to_owned())
}

#[tauri::command]
pub async fn app_update_check(app: tauri::AppHandle) -> Result<Option<AppUpdateInfo>, String> {
    if cfg!(debug_assertions) {
        return Ok(None);
    }
    let current_version = app.package_info().version.to_string();
    match check_release(&app, &current_version).await {
        Ok(info) => Ok(info),
        Err(error) => {
            eprintln!("App update check failed: {error}");
            Ok(None)
        }
    }
}

#[cfg(not(windows))]
async fn check_release(
    _app: &tauri::AppHandle,
    current_version: &str,
) -> Result<Option<AppUpdateInfo>, String> {
    let release = fetch_latest_release(current_version).await?;
    if !is_newer(current_version, &release.version) {
        return Ok(None);
    }
    Ok(Some(AppUpdateInfo {
        current_version: current_version.to_owned(),
        latest_version: release.version,
        release_url: release.html_url,
        notes: release.body,
        installable: false,
    }))
}

#[cfg(windows)]
use windows_install::check_release;

/// A verified installer kept between download and install, so an app that was
/// busy at install time can install later without downloading again.
#[derive(Debug)]
#[cfg_attr(not(windows), allow(dead_code))]
struct Downloaded<U> {
    version: String,
    update: U,
    bytes: Vec<u8>,
}

/// The kept download, only when it is the version the last check offered.
#[cfg_attr(not(windows), allow(dead_code))]
fn downloaded_for<'a, U>(
    kept: Option<&'a Downloaded<U>>,
    offered: Option<&str>,
) -> Result<&'a Downloaded<U>, String> {
    let offered = offered.ok_or_else(|| "更新の確認が済んでいません。".to_owned())?;
    let kept = kept.ok_or_else(|| "更新をまだダウンロードしていません。".to_owned())?;
    if kept.version != offered {
        return Err("提示した版と異なる更新です。".to_owned());
    }
    Ok(kept)
}

/// Runs right before the installer takes over; the flag records that the local
/// API is gone before it is stopped.
#[cfg_attr(not(windows), allow(dead_code))]
fn stop_before_exit(stopped: &AtomicBool, stop: impl FnOnce()) {
    stopped.store(true, Ordering::Release);
    stop();
}

#[derive(Debug, PartialEq, Eq)]
#[cfg_attr(not(windows), allow(dead_code))]
enum FailedInstall {
    Restart,
    Report(String),
}

/// Once the API is stopped a fresh start is the only sane state; before that the
/// app keeps running and reports the error.
#[cfg_attr(not(windows), allow(dead_code))]
fn after_failed_install(stopped: &AtomicBool, error: String) -> FailedInstall {
    if stopped.load(Ordering::Acquire) {
        FailedInstall::Restart
    } else {
        FailedInstall::Report(error)
    }
}

#[cfg(not(windows))]
const UNSUPPORTED: &str = "この環境ではアプリ内更新を利用できません。";

/// Downloads and verifies the offered installer and keeps it for install.
#[tauri::command]
pub async fn app_update_download(
    app: tauri::AppHandle,
    on_progress: tauri::ipc::Channel<UpdateProgress>,
) -> Result<(), String> {
    #[cfg(windows)]
    {
        windows_install::download(app, on_progress).await
    }
    #[cfg(not(windows))]
    {
        let _ = (app, on_progress);
        Err(UNSUPPORTED.to_owned())
    }
}

/// Installs the kept download; on success the installer exits the app.
#[tauri::command]
pub async fn app_update_install(app: tauri::AppHandle) -> Result<(), String> {
    #[cfg(windows)]
    {
        windows_install::install(app)
    }
    #[cfg(not(windows))]
    {
        let _ = app;
        Err(UNSUPPORTED.to_owned())
    }
}

#[cfg(windows)]
#[path = "app_update_windows.rs"]
mod windows_install;

#[cfg(test)]
mod tests {
    use super::{
        after_failed_install, downloaded_for, is_newer, parse_latest_release, stop_before_exit,
        Downloaded, FailedInstall,
    };
    use std::sync::atomic::{AtomicBool, Ordering};

    #[test]
    fn parses_latest_release() {
        let release = parse_latest_release(
            r####"{"tag_name":"v26.12.2","body":"### v26.12.1 からの変更","html_url":"https://github.com/NJ1216/irodori-scena/releases/tag/v26.12.2","draft":false,"prerelease":false,"assets":[]}"####,
        )
        .expect("a published release parses");
        assert_eq!(release.version, "26.12.2");
        assert_eq!(release.body, "### v26.12.1 からの変更");
        assert_eq!(
            release.html_url,
            "https://github.com/NJ1216/irodori-scena/releases/tag/v26.12.2"
        );
        let without_body = parse_latest_release(
            r#"{"tag_name":"26.12.3","body":null,"html_url":"https://example.test/r"}"#,
        )
        .expect("a release without notes still parses");
        assert_eq!(without_body.version, "26.12.3");
        assert_eq!(without_body.body, "");
    }

    #[test]
    fn rejects_draft_and_prerelease() {
        let draft =
            r#"{"tag_name":"v26.12.2","body":"","html_url":"u","draft":true,"prerelease":false}"#;
        let beta = r#"{"tag_name":"v26.12.3-beta.1","body":"","html_url":"u","draft":false,"prerelease":true}"#;
        assert!(parse_latest_release(draft).is_none());
        assert!(parse_latest_release(beta).is_none());
    }

    #[test]
    fn rejects_invalid_json() {
        assert!(parse_latest_release("").is_none());
        assert!(parse_latest_release("{\"tag_name\":").is_none());
        assert!(parse_latest_release(r#"{"message":"API rate limit exceeded"}"#).is_none());
        assert!(parse_latest_release(r#"{"tag_name":"","html_url":"u"}"#).is_none());
    }

    #[test]
    fn newer_uses_semver_precedence() {
        assert!(is_newer("26.12.1", "26.12.2"));
        assert!(is_newer("26.12.5-beta.1", "26.12.5"));
        assert!(!is_newer("26.12.5", "26.12.5-beta.1"));
        assert!(is_newer("26.9.30", "26.10.1"));
        assert!(!is_newer("26.12.2", "26.12.2"));
        assert!(!is_newer("26.12.2", "26.12.1"));
        assert!(!is_newer("26.12.1", "garbage"));
        assert!(!is_newer("garbage", "26.12.2"));
    }

    #[test]
    fn kept_download_must_match_the_offered_version() {
        let kept = Downloaded {
            version: "26.12.2".to_owned(),
            update: (),
            bytes: vec![1, 2, 3],
        };
        assert_eq!(
            downloaded_for(Some(&kept), Some("26.12.2")).unwrap().bytes,
            vec![1, 2, 3]
        );
        assert_eq!(
            downloaded_for(Some(&kept), None).unwrap_err(),
            "更新の確認が済んでいません。"
        );
        assert_eq!(
            downloaded_for::<()>(None, Some("26.12.2")).unwrap_err(),
            "更新をまだダウンロードしていません。"
        );
        assert_eq!(
            downloaded_for(Some(&kept), Some("26.12.3")).unwrap_err(),
            "提示した版と異なる更新です。"
        );
    }

    #[test]
    fn stopping_before_exit_marks_the_api_stopped_first() {
        let stopped = AtomicBool::new(false);
        let mut calls = 0;
        stop_before_exit(&stopped, || {
            assert!(
                stopped.load(Ordering::Acquire),
                "the flag is set before the API stops"
            );
            calls += 1;
        });
        assert_eq!(calls, 1);
        assert!(stopped.load(Ordering::Acquire));
    }

    #[test]
    fn a_failed_install_restarts_only_after_the_api_stopped() {
        let running = AtomicBool::new(false);
        assert_eq!(
            after_failed_install(&running, "bad".to_owned()),
            FailedInstall::Report("bad".to_owned())
        );
        let stopped = AtomicBool::new(true);
        assert_eq!(
            after_failed_install(&stopped, "bad".to_owned()),
            FailedInstall::Restart
        );
    }
}
