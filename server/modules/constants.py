from __future__ import annotations

import os
import re

from server.app_deps import threading, Path
from server.registry import deps

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# A shipped .app is read-only. Its supervisor points this to Application
# Support; development retains the repository-local scratch area.
DATA_ROOT = Path(os.environ.get("SCENA_DATA_ROOT", PROJECT_ROOT / "scena-data")).expanduser()

LLM_DEBUG_ROOT = DATA_ROOT / "debug" / "llm-drafts"

DEVELOPMENT_MODE_ENABLED = os.environ.get("SCENA_DEV_MODE") == "1"
LLM_DEBUG_ENABLED = DEVELOPMENT_MODE_ENABLED

LLM_YIELD_PROFILES_FILE = DATA_ROOT / "llm-yield-profiles.json"
LLM_TOKEN_RATIOS_FILE = DATA_ROOT / "llm-token-ratios.json"

LOCAL_LLM_ROOT = DATA_ROOT / "local-llm"

APP_STATE_FILE = DATA_ROOT / "app-state.json"

CONNECTION_SETTINGS_FILE = DATA_ROOT / "connection-settings.json"

TTS_ASSETS_ROOT = DATA_ROOT / "tts"
TTS_ENGINES_ROOT = TTS_ASSETS_ROOT / "engines"
TTS_ENVIRONMENTS_ROOT = TTS_ASSETS_ROOT / "environments"
TTS_MODELS_ROOT = TTS_ASSETS_ROOT / "models"
TTS_CODECS_ROOT = TTS_ASSETS_ROOT / "codecs"
TTS_WATERMARKS_ROOT = TTS_ASSETS_ROOT / "watermarks"
TTS_DOWNLOADS_ROOT = TTS_ASSETS_ROOT / "downloads"
TTS_REGISTRY_FILE = TTS_ASSETS_ROOT / "registry.json"

RHUBARB_ROOT = DATA_ROOT / "lipsync" / "rhubarb"
RHUBARB_RUNTIMES_ROOT = RHUBARB_ROOT / "runtimes"
RHUBARB_DOWNLOADS_ROOT = RHUBARB_ROOT / "downloads"
RHUBARB_CACHE_ROOT = RHUBARB_ROOT / "cache"

KEYCHAIN_SERVICE = "com.irodori-scena.llm-api-key"

KEYCHAIN_API_KEY_MARKER = "__irodori_scena_keychain__"

GLOBAL_CHARACTERS_ROOT = DATA_ROOT / "global-characters"

GLOBAL_CHARACTERS_FILE = GLOBAL_CHARACTERS_ROOT / "characters.json"

GLOBAL_MEDIA_ROOT = GLOBAL_CHARACTERS_ROOT / "media"

ACTIVE_PROJECT_ROOT = DATA_ROOT

ACTIVE_PROJECT_PATH: Path | None = None

PROJECT_FILE = ACTIVE_PROJECT_ROOT / "project.json"

MEDIA_ROOT = ACTIVE_PROJECT_ROOT / "media"

PROJECT_ROOT_LOCK = threading.RLock()

ENGINE_DEFAULT = PROJECT_ROOT.parent / "_ExternalRepos" / "Irodori-TTS"

VOICE_SAMPLE_TEXT = "こんにちは。私はあなたの物語に寄り添うために、ここにいます。"

CHECKPOINT = "Aratako/Irodori-TTS-v4.1-Small"

MTP_TARGET_REPO = "mlx-community/gemma-4-31b-it-nvfp4"

MTP_TARGET_REVISION = "a0a935b105621b98907915fa12f05348bb9c3c24"

MAX_DRAFT_CHUNK_CHARACTERS = 5000

MIN_DRAFT_CHUNK_CHARACTERS = 160

DRAFT_DIALOGUE_TOKEN_FLOOR = 1024

DRAFT_DIALOGUE_TOKEN_CEILING = 6144

# A dialogue response needs room for the line protocol and ordinary Japanese
# punctuation in addition to the spoken text itself.
DRAFT_DIALOGUE_TOKEN_OVERHEAD = 768
DRAFT_CONTEXT_SAFETY_MARGIN = 1024
# Context sizes an LLM call is rounded up to (4K to 1M tokens).
CONTEXT_TIERS = (4096, 8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576)
DRAFT_PROMPT_TOKEN_ESTIMATE_FLOOR = 1024


DRAFT_DEFAULT_YIELD_RATIO = 0.45

DRAFT_MIN_YIELD_RATIO = 0.25

DRAFT_MAX_YIELD_RATIO = 1.00

DRAFT_LOOKAHEAD_LINE_COUNT = 3

DRAFT_PROGRESS_CONTEXT = 10.0

DRAFT_PROGRESS_PLANNING = 20.0

DRAFT_PROGRESS_DIALOGUE_START = 20.0

DRAFT_PROGRESS_DIALOGUE_END = 90.0
DRAFT_PROGRESS_NOTATION_END = 95.0

LINE_SPEECH_RATE_MIN = 0.85

LINE_SPEECH_RATE_MAX = 1.35

DISALLOWED_SIMPLIFIED_CHINESE = frozenset(
    "这么说为个门见听话让过对吗没实问间开关应现样从进远动觉认给带种书车东长难无乐头脸们处变并层压严亲纱还"
)

IRODORI_EMOJI_CATALOG: tuple[tuple[str, str, str], ...] = (
    ("👂", "囁き", "耳元の音"),
    ("😮\u200d💨", "吐息", "溜息、寝息"),
    ("⏸️", "間", "沈黙"),
    ("🤭", "笑い", "くすくす、含み笑い"),
    ("🥵", "喘ぎ", "うめき声、唸り声"),
    ("📢", "エコー", "リバーブ"),
    ("😏", "からかう", "甘えるように"),
    ("🥺", "震え声", "自信なさげに"),
    ("🌬️", "息切れ", "荒い息遣い、呼吸音"),
    ("😮", "息をのむ", "Gasp"),
    ("👅", "舐める音", "咀嚼音、水音"),
    ("💋", "リップノイズ", "Lip smack"),
    ("🫶", "優しく", "Tenderly"),
    ("😭", "泣き声", "嗚咽、悲しみ"),
    ("😱", "悲鳴", "叫び、絶叫"),
    ("😪", "眠そう", "気だるげに"),
    ("😴", "寝言", "いびき"),
    ("⏩", "早口", "一気に、急いで"),
    ("📞", "電話越し", "スピーカー越し"),
    ("🐢", "ゆっくり", "Slowly"),
    ("🥤", "飲み込む", "唾を飲む音"),
    ("🤧", "咳・鼻", "咳き込み、鼻すすり"),
    ("😒", "舌打ち", "Tutting"),
    ("😰", "慌てる", "動揺、緊張、どもり"),
    ("😆", "喜び", "嬉しそうに"),
    ("💥", "勢いよく", "力強い勢い"),
    ("😠", "怒り", "不満げ、拗ねる"),
    ("😲", "驚き", "感嘆"),
    ("🥱", "あくび", "Yawn"),
    ("😖", "苦しげ", "Agonizingly"),
    ("😟", "心配", "不安そうに"),
    ("🫣", "照れ", "恥ずかしそうに"),
    ("🙄", "呆れ", "Exasperatedly"),
    ("😊", "楽しげ", "嬉しそうに"),
    ("😎", "得意げ", "自信ありげに"),
    ("👌", "相槌", "頷く音"),
    ("🙏", "懇願", "お願いするように"),
    ("🥴", "酔う", "Drunkenly"),
    ("🎵", "鼻歌", "Humming"),
    ("🤐", "口を塞ぐ", "Muffled"),
    ("😌", "安堵", "満足げに"),
    ("🤔", "疑問", "Questioning"),
    ("💪", "力強く", "力を込めて"),
    ("👃", "嗅ぐ音", "匂いを嗅ぐ音"),
    ("📖", "朗読", "ナレーション"),
)

IRODORI_EMOJIS = frozenset((item[0] for item in IRODORI_EMOJI_CATALOG))

NEGATIVE_TTS_CAPTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("echo-disabled", re.compile(r"(?:エコー|反響)(?:を)?(?:使わない|かけない|掛けない|させない|させず|なし|不要)")),
    ("reverb-disabled", re.compile(r"(?:リバーブ|残響)(?:を)?(?:使わない|かけない|掛けない|避ける|なし|不要)")),
    ("telephone-effect-disabled", re.compile(r"電話(?:越し|音質|効果)?(?:は|を)?(?:使わない|避ける|なし|不要)")),
)


def prohibited_negative_tts_caption_reason(value: str) -> str | None:
    """Reject explicit effect negation without treating lexical `ない` as negation."""
    compact = re.sub(r"\s+", "", value)
    return next((reason for reason, pattern in NEGATIVE_TTS_CAPTION_PATTERNS if pattern.search(compact)), None)

# Keep every officially supported emoji available for manual editing and parsing,
# while withholding known-unreliable effects from LLM-authored suggestions.
AI_PROPOSABLE_EMOJI_CATALOG = tuple(item for item in IRODORI_EMOJI_CATALOG if item[0] != "🤐")
AI_PROPOSABLE_EMOJIS = frozenset(item[0] for item in AI_PROPOSABLE_EMOJI_CATALOG)

TAIL_EVENT_EMOJIS = frozenset(
    {"😮\u200d💨", "🤭", "🥵", "🌬️", "😮", "👅", "💋", "🫶", "😭", "😱", "😴", "🥤", "🤧", "😒", "🥱", "🎵", "👌", "👃"}
)

def enforce_tutting_intent(text: str, stage_direction: str) -> str:
    """Discard AI-authored tutting annotations without explicit sound intent."""
    return text if "😒" not in text or "舌打ち" in stage_direction else text.replace("😒", "")



deps.register(
    __name__,
    [
        "ACTIVE_PROJECT_ROOT",
        "ACTIVE_PROJECT_PATH",
        "AI_PROPOSABLE_EMOJI_CATALOG",
        "AI_PROPOSABLE_EMOJIS",
        "APP_STATE_FILE",
        "prohibited_negative_tts_caption_reason",
        "CHECKPOINT",
        "CONNECTION_SETTINGS_FILE",
        "TTS_ASSETS_ROOT",
        "TTS_ENGINES_ROOT",
        "TTS_ENVIRONMENTS_ROOT",
        "TTS_MODELS_ROOT",
        "TTS_CODECS_ROOT",
        "TTS_WATERMARKS_ROOT",
        "TTS_DOWNLOADS_ROOT",
        "TTS_REGISTRY_FILE",
        "RHUBARB_ROOT",
        "RHUBARB_RUNTIMES_ROOT",
        "RHUBARB_DOWNLOADS_ROOT",
        "RHUBARB_CACHE_ROOT",
        "DATA_ROOT",
        "DISALLOWED_SIMPLIFIED_CHINESE",
        "CONTEXT_TIERS",
        "DRAFT_CONTEXT_SAFETY_MARGIN",
        "DRAFT_DEFAULT_YIELD_RATIO",
        "DRAFT_DIALOGUE_TOKEN_CEILING",
        "DRAFT_DIALOGUE_TOKEN_FLOOR",
        "DRAFT_DIALOGUE_TOKEN_OVERHEAD",
        "DRAFT_LOOKAHEAD_LINE_COUNT",
        "DRAFT_MAX_YIELD_RATIO",
        "DRAFT_MIN_YIELD_RATIO",
        "DRAFT_PROGRESS_CONTEXT",
        "DRAFT_PROGRESS_DIALOGUE_END",
        "DRAFT_PROGRESS_NOTATION_END",
        "DRAFT_PROGRESS_DIALOGUE_START",
        "DRAFT_PROGRESS_PLANNING",
        "DRAFT_PROMPT_TOKEN_ESTIMATE_FLOOR",
        "enforce_tutting_intent",
        "ENGINE_DEFAULT",
        "GLOBAL_CHARACTERS_FILE",
        "GLOBAL_CHARACTERS_ROOT",
        "GLOBAL_MEDIA_ROOT",
        "IRODORI_EMOJIS",
        "IRODORI_EMOJI_CATALOG",
        "KEYCHAIN_API_KEY_MARKER",
        "KEYCHAIN_SERVICE",
        "LINE_SPEECH_RATE_MAX",
        "LINE_SPEECH_RATE_MIN",
        "LLM_DEBUG_ROOT",
        "DEVELOPMENT_MODE_ENABLED",
        "LLM_DEBUG_ENABLED",
        "LOCAL_LLM_ROOT",
        "LLM_YIELD_PROFILES_FILE",
        "LLM_TOKEN_RATIOS_FILE",
        "MAX_DRAFT_CHUNK_CHARACTERS",
        "MEDIA_ROOT",
        "MIN_DRAFT_CHUNK_CHARACTERS",
        "MTP_TARGET_REPO",
        "MTP_TARGET_REVISION",
        "PROJECT_FILE",
        "PROJECT_ROOT",
        "PROJECT_ROOT_LOCK",
        "TAIL_EVENT_EMOJIS",
        "VOICE_SAMPLE_TEXT",
    ],
)
