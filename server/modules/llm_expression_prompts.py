"""Emoji-expression prompt rules for the LLM features; catalog data stays in constants."""
from __future__ import annotations

from typing import Any

from server.modules.base_delivery_proposals import base_delivery_rules
from server.modules.expression_vocabulary import PALETTE_LABELS, PALETTE_TAGS, SCOPE_LABELS, SCOPE_TAGS
from server.modules.tag_kinds import ALL_TAG_GROUPS, TAG_GROUPS, group_labels
from server.registry import deps

EMOJI_PERFORMANCE_RULEBOOK = """【SCENA 表情EMOJI演出ルール】
1. まず意図を「話し方」「非言語音」「音響効果」「間・速度」に分類し、直接対応するEMOJIを選ぶ。話し方: 👂・😏・🥺・🫶・😪・⏩・🐢・😰・😆・💥・😠・😲・😖・😟・🫣・🙄・😊・😎・🙏・🥴・😌・🤔・💪・📖。非言語音: 😮‍💨・🤭・🥵・🌬️・😮・👅・💋・😭・😱・😴・🥤・🤧・😒・🥱・🎵・👌・👃。音響効果: 📢・📞。間: ⏸️。
2. 行全体の基本テンポはrateで決め、局所的なテンポ・感情・声色は効かせたい最短語句の直前のEMOJIで決める。たとえば低いrateでも急がせたい語句の直前に⏩、高いrateでもためらわせたい語句の直前に🐢を置ける。
3. 非言語音はその音を入れたい位置に置き、文末なら発話後に続ける。咳、くしゃみ、舌打ち、あくび、飲み込み、鼻歌、いびき、咀嚼、相槌などは、本文またはト書きにその動作・音の根拠がある場合だけ使う。ただし😮‍💨・🤭・😭は、文脈から自然な吐息・含み笑い・泣き声が明確な場合も使える。
4. 似たEMOJIを混同しない。😮は実際に息をのむ音、😲は驚いた話し方。😪は眠そうな話し方、😴は寝言・いびき。👃は匂いを嗅ぐ音、🤧は咳・鼻すすり・くしゃみ・咳払い。📞は電話・スピーカー越し、📢はエコー・リバーブ。👌は実際の相槌・頷く音であり、文中の間や⏸️の代用にしない。🎵は実際の鼻歌で、楽しげな話し方には😊または😆を使う。🥤は実際に唾を飲み込む音で、飲み物や飲酒場面の記号にしない。
5. 📢は叫び・大声・強調を表すEMOJIではない。エコーまたはリバーブを実際に掛ける特殊演出専用であり、電話越し・反響する場所・内心など、その音響効果に特別な理由がある場合だけに使う。声量を上げたいだけなら😱・💥・😠など適切なEMOJI、rate、ト書きを使い、📢は使わない。
6. 同じ位置のEMOJIは原則1個にする。2個は明確に強調したい箇所だけ、3個は特別に強調したい箇所だけに限る。異種の組み合わせと同種反復は許可するが、機械的に複数化しない。例: 🐢🥺😖は、ゆっくり・自信なさそう・苦しげを特別に同時強調し、🐢🐢🥺は🐢の効果を特別に強める。同種反復で非言語音の長さ・回数・音量が比例して増えるとは仮定しない。4個以上は先頭3個だけを採用する。
7. 複合演技では、語句の直前の表情と文末の非言語音を組み合わせてよい。例: 「😭そんなひどいこと、言わないで…😭」は、前者で「そんなひどいこと」の言い方を悲しませ、後者で発話後の泣き声を狙う。
8. 効果が明確な箇所だけに使い、判断できない場合はEMOJIなしを選ぶ。全行への機械的な付与や、本文・ト書きへの説明文の追加はしない。効果解除用のEMOJIがあるとは仮定せず、局所効果は必要な最短語句にだけ指定する。
9. 発話後の非言語音は音声を延ばす可能性がある。直後の発話間隔を短くする目的で、line_endの非言語音と小さなgapを機械的に併用しない。
10. placementは、行全体の声色にはline_start、特定語句の言い方にはbefore_phrase、発話後の独立した非言語音または発話末尾へ効かせる効果にはline_endを使う。同じ演技意図を複数のplacementへ重複させない。
12. 😒は不満・嫌悪・呆れの感情記号ではなく、実際の舌打ち音専用。使う行はト書きにも「舌打ち」と明記し、実音を入れたい位置だけに置く。
13. 🤐は現行モデルで効果の再現性を確認できるまでAIから提案しない。手動で入力された🤐は削除・置換しない。
14. 🤔・👌・🫶は配置で効果範囲を使い分け、三配置のうち一つだけを選ぶ。line_startは発話冒頭から行全体、before_phraseは対象の一単語・最短語句だけ、line_endは文全体の語尾へ効かせる。🤔はline_startで冒頭に「ん？」と首をかしげるニュアンス、before_phraseで対象語だけを疑問調にして一度途切れるような間、line_endで文全体の語尾を疑問調にする。👌は相槌・頷く音、🫶は優しく寄り添う言い方という本来の用途を保ち、記号の見た目だけで機械的に付けない。"""


def emoji_annotation_schema() -> str:
    emoji_catalog = "、".join(
        (f"{emoji}={label}（{description}）" for emoji, label, description in deps.AI_PROPOSABLE_EMOJI_CATALOG)
    )
    return f"本文とト書きには絵文字を直接書かず、各行のemoji_annotationsへ必要な件数だけ指定する。使える絵文字と用途は次だけ: {emoji_catalog}。annotationはemoji、placement、targetを持つ。placementは、行全体へ効かせるline_start、特定語句の直前へ置くbefore_phrase、発話後の非言語音または発話末尾へ効かせるline_end。before_phraseではtargetに本文中の完全一致の語句を入れる。同じ位置に置くannotationは原則1件、明確な強調で2件、特別な強調で最大3件にする。ト書きに絵文字を入れない。\n{EMOJI_PERFORMANCE_RULEBOOK}"


_CAST_FILLER = "各発話では participating_casts の preferences.fillers に従う。「多めに自然に入れる」のキャストだけ、考える間・話題転換・反応にフィラーをやや多めに織り交ぜる。ただし毎文には入れず、他のキャストには必要な箇所だけにする。"


def _filler_guidance(request: deps.DraftRequest, per_cast: bool) -> str:
    if per_cast:
        return _CAST_FILLER
    return (
        "フィラーを普段より多めに使う。「え〜と」「んっと」「あの…」などを考える間や反応に自然に織り交ぜる。ただし毎文には入れない。"
        if request.filler_richness
        else "フィラーは必要な箇所にだけ自然に使い、過剰に繰り返さない。"
    )


def draft_tag_guidance(split_kinds: bool = False) -> str:
    if split_kinds:
        return (
            "各発話では participating_casts の preferences.tags と preferences.tag_kinds に従う。「許可」のキャストだけ、"
            "tag_kindsに挙げた種類のタグを演技上適切な箇所でtagsへ提案し、挙げていない種類のタグや「禁止」のキャストのtagsは出さない。"
        )
    return "各発話では participating_casts の preferences.tags に従う。「許可」のキャストだけ演技上適切な表情タグをtagsへ提案し、「禁止」のキャストではtagsを出さない。"


def draft_expression_guidance(request: deps.DraftRequest) -> tuple[str, str]:
    cast_settings = getattr(request, "cast_settings", {})
    if getattr(request, "expression_control", "emoji") == "tags":
        return (draft_tag_guidance(getattr(request, "sound_tags", None) is not None), _filler_guidance(request, bool(cast_settings)))
    if cast_settings:
        return (
            f"各発話では participating_casts の preferences.emoji に従う。「許可」のキャストだけ演技上適切な表情絵文字を使い、「禁止」のキャストではemoji_annotationsを出さない。{deps.emoji_annotation_schema()}",
            _filler_guidance(request, True),
        )
    emoji_schema = deps.emoji_annotation_schema()
    emoji = (
        f"Irodori-TTSの表情絵文字を使う。{emoji_schema}"
        if request.emoji_expressions
        else "表情絵文字は使わず、emoji_annotationsを出さない。"
    )
    return (emoji, _filler_guidance(request, False))


_EMOJI_DIALOGUE = {
    "field": "emoji",
    "enabled_key": "emoji_enabled_by_cast",
    "body_rule": "台詞本文にはUnicode絵文字を一切出力しない。許可された表情EMOJIだけをemojiフィールドへアンカー形式で提案する。",
    "no_marks": "本文に絵文字や@アンカーを書かず、emojiフィールドだけへ書く。",
}
_TAG_DIALOGUE = {
    "field": "tags",
    "enabled_key": "tags_enabled_by_cast",
    "body_rule": "台詞本文には[ ]や< >で囲んだタグ・記号を一切書かない。表情タグはtagsフィールドへ`タグ@対象`形式だけで提案する。",
    "no_marks": "本文にタグや@アンカーを書かず、tagsフィールドだけへ書く。",
}


def dialogue_expression_text(tags: bool) -> dict[str, str]:
    """Wording of the dialogue prompt that differs between the generations."""
    return _TAG_DIALOGUE if tags else _EMOJI_DIALOGUE


def dialogue_cast_expression_rules(tags: bool, split_kinds: bool = False) -> str:
    if tags:
        kinds = "tagsの種類はparticipating_castsのpreferences.tag_kindsに挙げたものだけにする。" if split_kinds else ""
        return (
            "各発話ではrequest_settings.tags_enabled_by_castをspeakerごとに必ず適用する。"
            "trueのspeakerでは演技上適切な箇所へtagsを積極的に提案できるが、全行への付与はしない。"
            f"{kinds}falseのspeakerはtagsを必ずnullまたはNONEにする。"
        )
    return (
        "各発話ではrequest_settings.emoji_enabled_by_castをspeakerごとに必ず適用する。"
        "trueのspeakerでは演技上適切な箇所へemojiを積極的に提案できるが、全行への付与はしない。"
        "falseのspeakerはemojiを必ずnullまたはNONEにする。"
    )


def dialogue_output_record(simultaneous: bool, tags: bool, kinds: frozenset[str] = ALL_TAG_GROUPS) -> str:
    """The one-line record of the text dialogue protocol. A tags job (owner decision 2026-12-11) shows a real tag
    instead of placeholders, writes the whole-line delivery as a line-start tag (no base field) and drops the NORMAL
    row type when simultaneous cues are off; the v4.1 record is pinned (test_llm_v41_prompt_golden.py)."""
    if not tags:
        normal = "`NORMAL|A|台詞本文||emoji=NONE|rate=1.00|gap=0.70|direction=穏やかに`"
        return normal if not simultaneous else (
            f"{normal} または `SIM:S1|A|台詞本文||emoji=NONE|rate=1.00|gap=0.70|direction=明るく`")
    sample = text_tag_sample(kinds)
    normal = f"`{'NORMAL|' if simultaneous else ''}A|台詞本文||tags={sample}|rate=1.00|gap=0.70|direction=穏やかに`"
    if not simultaneous:
        return normal
    return f"{normal} または `SIM:S1|A|台詞本文||tags={sample}|rate=1.00|gap=0.70|direction=明るく`"


def text_tag_sample(kinds: frozenset[str]) -> str:
    """A tags record that fits the text record's sample line (台詞本文) for the first enabled kind."""
    if "expression" in kinds or not kinds:
        return "calm@line_start"
    if "sound" in kinds:
        return _tag_sample(frozenset({"sound"}))
    return f"<{SCOPE_TAGS[0]}>@台詞"


def _tag_sample(kinds: frozenset[str]) -> str:
    """An example record of the first enabled kind, for the schema-mode example line (text: 今日は楽しみだね。)."""
    if "expression" in kinds:
        return "calm@line_start"
    if "sound" in kinds:
        return f"{next(tag for tag, kind in PALETTE_TAGS.items() if kind == 'sound')}@line_end"
    return f"<{SCOPE_TAGS[0]}>@楽しみ"


def dialogue_schema_example(
    tags: bool, enabled_by_alias: dict[str, bool], allowed: set[str], kinds: frozenset[str] = ALL_TAG_GROUPS,
) -> dict[str, Any]:
    """The one-line example of the schema-mode dialogue response."""
    field = "tags" if tags else "emoji"
    lines = []
    enabled = next((alias for alias, value in enabled_by_alias.items() if value), None)
    disabled = next((alias for alias, value in enabled_by_alias.items() if not value), None)
    sample = _tag_sample(kinds) if tags else (f"{next(iter(sorted(allowed)))}@楽しみ" if allowed else "")
    # A tags job never shows "cue":"NORMAL" (cue is only ever SIM:S1; gemma4:12b copied NORMAL onto 663 of 881 cues).
    cue = None if tags else "NORMAL"
    if enabled and sample:
        lines.append({"speaker": enabled, "text": "今日は楽しみだね。", field: sample, "rate": "1.00", "gap": "0.70",
                      "direction": "明るく", "cue": cue})
    if disabled:
        lines.append({"speaker": disabled, "text": "うん、行こう。", field: None,
                      "rate": "1.00", "gap": "0.70", "direction": "穏やかに", "cue": cue})
    if not lines:
        lines.append({"speaker": next(iter(enabled_by_alias), "A"), "text": "うん、行こう。", field: None,
                      "rate": "1.00", "gap": "0.70", "direction": "穏やかに", "cue": cue})
    return {"developments": [{"id": "D1.1", "lines": lines}]}


def tag_field_rules(policy: Any) -> str:
    """Tag part of the draft performance-direction rules; the pace rules hold whichever casts have tags on."""
    rules = tag_pace_rules()
    cast_kinds = list(policy.tag_kinds_by_cast.values())
    kinds = frozenset().union(*cast_kinds)
    if kinds:
        mixed = any(item not in (ALL_TAG_GROUPS, frozenset()) for item in cast_kinds)
        permitted = (
            "表情タグ=許可の行だけに提案し、" if not mixed else
            "各行のキャストに許可された種類（行の表情タグ・音タグ・範囲タグ=許可、またはpreferences.tag_kinds）のタグだけを提案し、"
        )
        rules += (
            tag_performance_rulebook(kinds) + "\n"
            f"tagsは`タグ@対象`を`;`で区切って返す。タグを本文やdirectionへ書かず、{permitted}全行への機械的な付与はしない。"
        )
    return rules


def emoji_direction_protocol() -> str:
    """Emoji sentences of the AI-direction output protocol."""
    return (
        "emojiは`絵文字列@元本文に完全一致する連続語句`の形で書き、複数の提案は`;`で区切る。"
        "アンカーは曖昧さのない最短の語句とし、既存のEMOJIを含めない。"
        "自然な語句の区切りを選び、単語を分割しない。`おはようございます`には`😊@おは`ではなく`😊@おはよう`を使う。"
        "EMOJIは通常1個、はっきりした強調のときだけ2個、例外的な強調のときだけ3個にする。"
        "既存のEMOJIを機械的に写したり、同じアンカーを繰り返したり、全行を飾ったり、音量のために📢を使ったりしない。"
        "音として明確に正当化できる効果がないときはemojiを省略する。表情EMOJI=禁止の行ではemoji項目を省略する。\n"
    )


def emoji_field_rules(policy: Any) -> str:
    """Emoji part of the performance-direction prompt rules (rulebook first)."""
    emoji_rules = EMOJI_PERFORMANCE_RULEBOOK if policy.emoji and policy.allowed_emojis else ""
    return (
        f"{emoji_rules}\n"
        "emojiは許可EMOJIから選び、`絵文字列@本文に完全一致する最短語句`形式で最大3個、"
        "複数候補は`;`で区切る。@の右側は必ずその行の日本語本文から一字一句そのまま複写する。"
        "`emoji=😆@楽しい`は正しいが、`emoji=😆@😆`、`emoji=😆@start`、本文にない語句は無効。"
        "本文やdirectionへ絵文字を書かない。EMOJI許可の行を一律NONEにせず、笑い、泣き、息、"
        "明確な感情・声色・速度感が音声として自然な行では独立AI演出と同じ基準で積極的に提案する。"
        "ただし件数合わせや全行への機械的付与はしない。"
    )


def _tag_hints(tags: list[str], labels: dict[str, str]) -> str:
    return "、".join(f"{tag}（{labels[tag]}）" for tag in tags)


def _palette_hints(kind: str) -> str:
    return _tag_hints([tag for tag, tag_kind in PALETTE_TAGS.items() if tag_kind == kind], PALETTE_LABELS)


_TAG_RULES_INTRO = (
    "tagsには英語のタグだけを書き、`タグ@対象`を`;`で区切って並べる。対象は、行全体へ効かせるline_start、"
    "発話後に置くline_end、または本文に完全一致する最短語句。同じ語句が複数ある場合は`@語句#2`のように出現順を付ける。"
    "タグ・理由を本文、direction、ト書きへ書かない。日本語をタグにしない。"
)
_SCOPE_USAGE = (
    "打ち明け話・内緒話の部分は<whisper>、落ち着かせる・寄り添う部分は<soft>、噛みしめる・言い聞かせる部分は<slow>、"
    "焦り・まくし立てる早口の部分は<fast>、呼びかけ・怒鳴り・遠くへ届かせる部分は<forceful>、一番伝えたい語句は<emphasis>、"
    "対比や訂正の一語は<stress>を使う。1行の中で話し方が変わる箇所が複数あれば、範囲タグを複数付けてよい。"
)
_TAG_RULES_CLOSING = "効果が明確な箇所だけに使い、全行へ機械的には付けない。判断できない場合はtagsを書かない。"


def tag_performance_rulebook(kinds: frozenset[str] = ALL_TAG_GROUPS) -> str:
    """Tag rules for the AI-direction prompt; only the rule blocks of the enabled kinds (表情, 音, 範囲) are included."""
    expression, sound, scope = (group in kinds for group in TAG_GROUPS)
    rules = [_TAG_RULES_INTRO]
    if expression:
        rules.append(f"話し方タグは行頭または語句の直前に置き、line_endには置かない。候補: {_palette_hints('delivery')}。")
    if sound:
        rules.append(f"音タグは音を入れたい位置に置き、発話後ならline_end。本文またはト書きに根拠がある場合だけ使う。候補: {_palette_hints('sound')}。")
    if scope:
        rules.append(
            "範囲タグは`<名前>@語句`と書き、その語句だけを囲む。必ず語句を指定し、範囲を交差させず、"
            f"同じ範囲タグを入れ子にしない。候補: {_tag_hints(list(SCOPE_LABELS), SCOPE_LABELS)}。"
            f"{_SCOPE_USAGE}"
        )
    if expression:
        rules.append(
            "自由タグはここにない英語タグで、パレットで表せない場合だけ使う。小文字の英字・数字・空白・カンマ・アポストロフィ・"
            "ハイフンだけで2〜80字、必ず`~理由`（日本語1行）を付ける。性的な発声やキス音を想起させるタグは使わない。"
        )
    if scope:
        rules.append("語句の途中だけ速度を変えたいときは、その語句に<slow>または<fast>を使う。行全体を<slow>・<fast>で囲まない。")
    rules.append(
        "表情がはっきりした行には話し方タグを少なくとも1つ付けるが、全行へ機械的には付けない。判断できない場合はtagsを書かない。"
        if expression else _TAG_RULES_CLOSING
    )
    numbered = [f"{number}. {rule}" for number, rule in enumerate(rules, 1)]
    if expression:
        numbered.append(base_delivery_rules(len(numbered) + 1))
    heading = "表情" if kinds == ALL_TAG_GROUPS else group_labels(kinds)  # all kinds keeps the established heading
    return f"【SCENA {heading}タグ演出ルール】\n" + "\n".join(numbered)


def tag_pace_rules() -> str:
    """Pace and ト書き rules that hold on every tags job, whichever casts have tags on."""
    return (
        "【話速・ト書きの役割】rateは行全体の基本テンポを決める。directionはその行全体の感情・話し方・様子を書き、"
        "声質・年齢・性別など声そのものの説明はしない。\n"
    )


def voice_design_tag_rules() -> str:
    """Tag rules for the Voice Design suggestion prompt: trial and emotion lines only, no free tags."""
    return (
        "【表情タグのルール】\n"
        "1. *_TAGSには英語のタグだけを書き、`TAG@TARGET[#N]`の形の記録を`;`で区切って並べる。TARGETは、行全体へ効かせるline_start、"
        "または対応する*_TEXTに完全一致する最短語句。同じ語句が複数ある場合は`@語句#2`のように出現順を付ける。"
        "タグを*_TEXTやNOTESへ書かない。日本語をタグにしない。\n"
        f"2. 話し方タグは行頭または語句の直前に置く。候補: {_palette_hints('delivery')}。\n"
        f"3. 音タグは音を入れたい位置に置き、発話後ならline_end。候補: {_palette_hints('sound')}。\n"
        "4. 範囲タグは`<名前>@語句`と書き、その語句だけを囲む。必ず語句を指定し、範囲を交差させず、"
        "同じ範囲タグを入れ子にせず、行全体を<slow>・<fast>で囲まない。"
        f"候補: {_tag_hints(list(SCOPE_LABELS), SCOPE_LABELS)}。\n"
        "5. 候補にない自由なタグは使わない。性的な発声やキス音を想起させるタグも使わない。\n"
        "6. 表情がはっきりした台詞に話し方タグを付けてよいが、必須ではない。付けない場合はNONEにする。"
    )


def tag_direction_protocol(active: bool, kinds: frozenset[str] = frozenset({"expression"})) -> str:
    """Tag sentences of the AI-direction output protocol; the whole-line delivery is a line-start tag (no base field)."""
    if not active:
        return ""
    base = (
        "行全体の基本の話し方は話し方タグを`@line_start`で書き、別の欄にはしない。"
        if "expression" in kinds else ""
    )
    omit = (
        "表情タグ=禁止の行ではtags項目を省略する。\n"
        if kinds == frozenset({"expression"}) else
        "行が禁止（表情タグ・音タグ・範囲タグ）としている種類のタグは提案しない。すべての種類が禁止の行ではtags項目を省略する。\n"
    )
    return (
        "tagsは`TAG@TARGET[#N][~REASON]`の記録を`;`で区切って書く（タグのルールのとおり）。"
        + base
        + "TARGETはline_start、line_end、または行から一字一句そのまま写した最短の語句。"
        "音として明確に正当化できる効果がないときはtagsを省略する。"
        + omit
    )


deps.register(
    __name__,
    ["EMOJI_PERFORMANCE_RULEBOOK", "dialogue_cast_expression_rules", "dialogue_expression_text", "dialogue_output_record",
     "dialogue_schema_example", "tag_field_rules", "text_tag_sample", "draft_expression_guidance", "emoji_annotation_schema",
     "emoji_direction_protocol", "emoji_field_rules", "tag_direction_protocol", "tag_pace_rules", "tag_performance_rulebook",
     "voice_design_tag_rules"],
)
