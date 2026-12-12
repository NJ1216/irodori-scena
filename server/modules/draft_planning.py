from __future__ import annotations
from server.app_deps import (
    math,
    re,
    unicodedata,
    Path,
    Any,
    Callable,
    parse_dialogue_protocol,
)
from server.registry import deps
from server.modules.draft_scene_weight import PLAN_WEIGHT_INSTRUCTION
from server.modules.draft_single_stage import one_line
from server.modules.ollama_context import DraftContextError

def draft_reader_introduction(character: dict[str, Any]) -> str:
    """Build narrative fallback copy without exposing the structured profile layout."""
    details = deps.normalize_character_profile_details(character.get("profileDetails"))
    name = str(character.get("name", "")).strip() or "この人物"
    role = str(details.get("role", "")).strip()
    personality = str(details.get("personality", "")).strip()
    if role and personality:
        opening = f"{name}は、{role}を務める{personality}な人物。"
    elif role:
        opening = f"{name}は、{role}として登場する人物。"
    elif personality:
        opening = f"{name}は、{personality}な人物。"
    else:
        opening = f"{name}は、この台本の登場人物。"
    return opening


def draft_text_cast_context(cast_context: list[dict[str, Any]]) -> list[dict[str, Any]]:
    text_context: list[dict[str, Any]] = []
    for cast in cast_context:
        copied = dict(cast)
        preferences = cast.get("preferences", {})
        if isinstance(preferences, dict):
            copied["preferences"] = {key: value for key, value in preferences.items() if key not in {"emoji", "tags"}}
        text_context.append(copied)
    return text_context


def _draft_plan_texts(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _draft_plan_text(value: Any, fallback: str = "") -> str:
    return str(value).strip() if isinstance(value, str) and value.strip() else fallback


def _plan_script_title(plan: dict[str, Any]) -> str:
    """Plan title, else the first title the model gave a chapter (never a generated placeholder), else the default."""
    candidates = [plan.get("title")]
    raw_chapters = plan.get("chapters")
    candidates += [raw.get("title") for raw in raw_chapters if isinstance(raw, dict)] if isinstance(raw_chapters, list) else []
    for candidate in candidates:
        text = one_line(deps.strip_draft_emojis(candidate)) if isinstance(candidate, str) else ""
        if text:
            return text
    return "生成台本"


def _normalized_draft_chapter(
    raw_chapter: dict[str, Any], number: int, *, fallback_title: str | None = None,
) -> dict[str, Any] | None:
    title = _draft_plan_text(raw_chapter.get("title"), fallback_title or f"第{number}部")
    objective = _draft_plan_text(raw_chapter.get("objective"))[:220]
    raw_beats = raw_chapter.get("beats")
    raw_weights = raw_chapter.get("beat_weights") if isinstance(raw_chapter.get("beat_weights"), list) else []
    # Each weight stays with its own scene when an empty scene is dropped (a missing weight is read as normal).
    pairs = [(str(item).strip()[:240], raw_weights[index] if index < len(raw_weights) else "normal")
             for index, item in enumerate(raw_beats if isinstance(raw_beats, list) else _draft_plan_texts(raw_beats))
             if str(item).strip()][:12]
    beats = [beat for beat, _ in pairs]
    continuity = [item[:180] for item in _draft_plan_texts(raw_chapter.get("continuity_requirements"))[:4]]
    if not objective and (not beats):
        return None
    return {
        "title": title[:60],
        "objective": objective or "この章で会話と出来事を前へ進める。",
        "beats": beats or ["登場人物の反応と具体的なやり取りを描く。"],
        "beat_weights": [weight for _, weight in pairs],
        "continuity_requirements": continuity or ["これまでに確立した人物設定と関係性を守る。"],
        "opening_state": _draft_plan_text(raw_chapter.get("opening_state"))[:180],
        "closing_state": _draft_plan_text(raw_chapter.get("closing_state"))[:180],
        "novelty_requirement": _draft_plan_text(raw_chapter.get("novelty_requirement"))[:180],
    }


def complete_draft_plan(
    plan: dict[str, Any], request: deps.DraftRequest, *, chunk_count: int
) -> tuple[dict[str, Any], bool]:
    """Return a usable, exactly-sized chapter plan even when the LLM is loose.

    Local models occasionally omit a chapter, return an outline as a single
    object, or over-split one.  The chapter plan is only scaffolding for the
    actual draft, so failing the entire job here is worse than deterministically
    completing that scaffolding while retaining every useful outline detail.
    """
    raw_chapters = plan.get("chapters") if isinstance(plan, dict) else None
    source_chapters = raw_chapters if isinstance(raw_chapters, list) else []
    normalized: list[dict[str, Any]] = []
    for number, raw_chapter in enumerate(source_chapters, start=1):
        if not isinstance(raw_chapter, dict):
            continue
        chapter = _normalized_draft_chapter(raw_chapter, number)
        if chapter:
            normalized.append(chapter)
    repaired = not isinstance(raw_chapters, list) or len(normalized) != chunk_count
    if len(normalized) > chunk_count:
        buckets: list[list[dict[str, Any]]] = [[] for _ in range(chunk_count)]
        for index, chapter in enumerate(normalized):
            bucket = min(chunk_count - 1, index * chunk_count // len(normalized))
            buckets[bucket].append(chapter)
        normalized = [
            {
                "title": "・".join((chapter["title"] for chapter in bucket)),
                "objective": " ".join((chapter["objective"] for chapter in bucket)),
                "beats": [beat for chapter in bucket for beat in chapter["beats"]],
                "beat_weights": [weight for chapter in bucket
                                 for weight in (chapter["beat_weights"] + ["normal"] * len(chapter["beats"]))[
                                     :len(chapter["beats"])]],
                "continuity_requirements": [item for chapter in bucket for item in chapter["continuity_requirements"]],
                "opening_state": bucket[0].get("opening_state", ""),
                "closing_state": bucket[-1].get("closing_state", ""),
                "novelty_requirement": "・".join(
                    (chapter.get("novelty_requirement", "") for chapter in bucket if chapter.get("novelty_requirement"))
                ),
            }
            for bucket in buckets
            if bucket
        ]
    while len(normalized) < chunk_count:
        number = len(normalized) + 1
        normalized.append(deps.fallback_draft_chapter(request, number, chunk_count))
    completed = dict(plan) if isinstance(plan, dict) else {}
    completed["title"] = str(completed.get("title", "")).strip() or "生成台本"
    completed["story_bible"] = (str(completed.get("story_bible", "")).strip() or request.theme.strip())[:1600]
    completed["chapters"] = normalized[:chunk_count]
    return (completed, repaired)


_PLAN_SYSTEM_PROMPT = """あなたは日本語の音声ドラマ脚本の構成作家です。本文台詞はまだ書きません。これは scena-draft-plan-hierarchical-v2 プロトコルです。
長い台本を複数章に分けても、物語・会話・感情の連続性が破綻しない全体設計を作ってください。各章では初めて起こる出来事・明かす情報・感情や関係の変化を決め、前章の言い換え、同じ反応の反復、結末後の蛇足を避けます。
章は物語上のまとまりです。技術的な生成分割数ではありません。作者の章立ては内容を保持し、必要なら自然に統合・分割できます。各章を、モデルが一度で意味的に完結できる場面へ分け、scenes に各場面の purpose・start・end を必ず与えてください。文字数で一場面を分断せず、能力上限を超える内容は開始状態と終了状態が異なる複数場面として設計します。最終章で結末を完了してください。
構成の時点で実際に話す出来事・具体例・質問と答え・判断を決めてください。「近況を語る」「テーマを深掘りする」「盛り上がる」のような枠だけでは本文の内容が不足します。作者が題材を指定していない箇所は、その舞台で自然な具体的内容を創作して各場面へ一度ずつ配分します。挨拶と締めは短く、本編は別々の新情報を持つ複数場面にします。終了状態は「語り続ける」ではなく、その場面で何が分かった・決まった状態かを書いてください。
作者が物語の終了条件を明示している場合だけ、kind=endingのtextにその条件の原文を一字も変えず引用してください。末尾の一文を自動的に結末と解釈しないでください。演出・文体・話し方の指示は結末ではありません。明示条件がなければendingを返さず、最終場面の終了状態で自然に締めてください。明示された結末は最終場面へ一度だけ組み込み、独立した重複場面を追加しないでください。
participating_casts の一人称・呼び方・関係性・話し方と preferences.priority を守ってください。
二人称代名詞と敬称は別の制約です。参加キャスト間の relations.address があれば最優先し、なければ自然な日本語の呼称を選びます。基本の敬称は人名や明示された呼称へ付けるもので、二人称代名詞へ機械的に連結して「あなたさん」「君さん」のような呼び方を作ってはいけません。
theme_or_situation は作者が指定した最上位の事実制約です。キャストの職業・背景・原作世界観は口調や反応の参考に留め、作者が指定していない事件・組織・生死の危機・舞台へ変更してはいけません。
theme_adaptation の mode と instruction に従い、入力の情報量を指定尺に適合させてください。source_sections は作者入力を失わないための証拠であり、章数の指定ではありません。複数区間を一章へ自然に統合して構いません。expandでは作者入力と矛盾しない具体的な進展を創作し、compressでは重要条件と結末を残して説明や枝葉を統合し、preserveでは情報量を保って構成化します。
選別済みの任意設定も使用必須ではなく、自然な場合だけ短く言及できる参考情報です。テーマと現在の会話目的を最優先し、設定を順番に紹介したり台詞で自己申告させたりしないでください。無関係な趣味・好物・苦手・職業・過去を話題や事件のきっかけにせず、設定を使わなくても人物像と矛盾しなければ正常です。作者がテーマ文で明示した設定は題材として優先してください。
キャスト名は participating_casts の name と完全一致させ、簡体字中国語を混ぜず自然な日本語で書いてください。Unicode絵文字は一切出力しないでください。
台本タイトルに加え、各章にも内容を端的に表す短い固有タイトルを付けてください。全体を貫く事実・目的・結末、各章の目的・開始状態・具体的展開・終了状態・新規性・継続条件を返してください。"""
_PLAN_SYSTEM_PROMPT += (
    "\nparticipating_casts全員について短いcast記号ごとに一意に、この台本での日本語の役割と"
    "この台本を読む人のための自然な人物紹介を返してください。"
    "短いcast記号ごとに一意に1行ずつ返してください。人物紹介は一〜二文の叙述にし、"
    "小説・漫画の登場人物紹介のように、この台本での立場、性格、他者との関わりを短くまとめてください。"
    "profile内の項目名を転記した「名前：… 読み：… 年齢：…」のようなプロフィール表・データベース表現は禁止です。"
    "reader_facing_introduction_seedは自然文の参考であり、項目表へ展開してはいけません。"
    "演技指示・命令・制作メモ（「〜口調で話す」「〜と呼ぶ」「〜ように接する」など）は書かないでください。"
)


def _planned_chapters(
    request: deps.DraftRequest, plan: dict[str, Any], theme_sections: list[dict[str, Any]], story_chapter_count: int,
) -> list[dict[str, Any]]:
    """The model's chapters, normalized and given their share of the author's source sections; [] when none usable."""
    raw_chapters = plan.get("chapters", [])
    chapters = []
    for index, raw in enumerate(raw_chapters if isinstance(raw_chapters, list) else []):
        if not isinstance(raw, dict):
            continue
        fallback_title = deps.fallback_draft_chapter(request, index + 1, story_chapter_count)["title"]
        chapter = _normalized_draft_chapter(raw, index + 1, fallback_title=fallback_title)
        if chapter:
            start = index * len(theme_sections) // max(1, len(raw_chapters))
            end = (index + 1) * len(theme_sections) // max(1, len(raw_chapters))
            assigned = theme_sections[start:max(start + 1, end)]
            chapter["chapter_id"] = f"C{len(chapters) + 1}"
            chapter["source_section_ids"] = [section["id"] for section in assigned]
            chapters.append(chapter)
    if chapters:
        completed, _repaired = complete_draft_plan(
            {**plan, "chapters": chapters}, request, chunk_count=story_chapter_count,
        )
        chapters = completed["chapters"]
    return chapters


def _fallback_plan(
    request: deps.DraftRequest, error: Exception, theme_sections: list[dict[str, Any]],
    outline_policy: dict[str, Any], story_chapter_count: int, beats_per_chapter: int,
) -> dict[str, Any]:
    """The plan used when the planning call fails for a reason other than transport, context or cancellation."""
    ending = deps.draft_author_ending(request.theme, theme_sections)
    return {
        "title": "生成台本", "story_bible": request.theme.strip(),
        "chapters": deps.fallback_story_chapters(
            request, story_chapter_count, minimum_beats=beats_per_chapter,
        ),
        "_planning_fallback_used": True,
        "_planning_fallback_reason": f"planning_error:{type(error).__name__}",
        "_source_sections": theme_sections, "_author_ending": ending,
        "_theme_adaptation": outline_policy,
    }


def create_draft_plan(
    request: deps.DraftRequest,
    *,
    cast_context: list[dict[str, Any]],
    chunk_count: int,
    core_block_count: int | None = None,
    target_characters: int,
    token_budget: int,
    debug_directory: Path,
    on_call: Callable[[int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    job_id: str | None = None,
    benchmark_seed: int | None = None,
) -> dict[str, Any]:
    theme_sections = deps.draft_theme_sections(request.theme)
    outline_policy = deps.draft_outline_policy(request.target_minutes, request.theme)
    story_chapter_count = int(outline_policy["story_chapters"])
    beats_per_chapter = max(2, math.ceil(deps.required_draft_developments(
        target_characters, deps.safe_draft_chapter_characters(token_budget), story_chapter_count) / story_chapter_count))
    shared_block = deps.uses_shared_job_block(request)
    opening: dict[str, Any] = (
        {"reader_facing_introduction_seeds": deps.draft_introduction_seeds(cast_context)} if shared_block else
        {"participating_casts": cast_context, "theme_or_situation": request.theme})
    user = {
        **opening,
        "source_sections": theme_sections,
        "suggested_story_chapters": story_chapter_count,
        "minimum_developments_per_chapter": beats_per_chapter,
        "target_minutes": request.target_minutes,
        "total_spoken_character_budget": target_characters,
        "theme_adaptation": outline_policy,
    }
    if on_call:
        on_call(1)
    tags_job = request.expression_control == "tags"
    planning_output_tokens = min(token_budget, max(2048, story_chapter_count * beats_per_chapter * 320))
    try:
        result = deps.complete_records(
            request,
            contract=deps.draft_plan_contract({str(item.get("cast", "")) for item in cast_context}, tags=tags_job,
                                              cast_names={str(item.get("cast", "")): str(item.get("name", "")) for item in cast_context},
                                              ordered_strict=request.provider == "scena-local"),
            system=((deps.draft_shared_job_block(request, cast_context) if shared_block else "") + _PLAN_SYSTEM_PROMPT
                    + (PLAN_WEIGHT_INSTRUCTION if tags_job else "")),
            user=user,
            max_tokens=planning_output_tokens,
            temperature=0.55,
            stream=tags_job and deps.ollama_structured_enabled(request),  # a stream can be stopped when it degenerates
            debug_response_path=debug_directory / "plan-attempt-1.txt",
            should_cancel=should_cancel,
            job_id=job_id,
            benchmark_seed=benchmark_seed,
        )
    except deps.GenerationCancelled:
        raise
    except Exception as error:
        if isinstance(error, (deps.TransportFailure, DraftContextError)):
            raise
        return _fallback_plan(request, error, theme_sections, outline_policy, story_chapter_count, beats_per_chapter)
    if should_cancel and should_cancel():
        raise deps.GenerationCancelled("台本生成をキャンセルしました。")
    plan = deps.plan_from_records(result.records)
    chapters = _planned_chapters(request, plan, theme_sections, story_chapter_count)
    fallback_used = not chapters
    fallback_reason = ""
    if not chapters:
        chapters = deps.fallback_story_chapters(
            request, story_chapter_count, minimum_beats=beats_per_chapter,
        )
        if not result.raw_response.strip():
            fallback_reason = "empty_response"
        elif result.transport.partial:
            fallback_reason = "truncated_response_without_usable_chapter"
        else:
            fallback_reason = "no_usable_chapter"
    ending = deps.draft_author_ending(request.theme, theme_sections, plan.get("ending_quotes"))
    if ending:
        chapters[-1]["author_ending"] = ending
        chapters[-1]["closing_state"] = ending["text"]
    plan["title"] = _plan_script_title(plan)  # reads the model's own chapter titles, so before they are replaced
    plan["chapters"] = chapters
    plan["story_bible"] = str(plan.get("story_bible", "")).strip() or request.theme.strip()
    plan["_planning_fallback_used"] = fallback_used
    plan["_planning_fallback_reason"] = fallback_reason
    plan["_source_sections"] = theme_sections
    plan["_author_ending"] = ending
    plan["_theme_adaptation"] = outline_policy
    return plan


def compact_draft_chapter_outline(chapters: list[dict[str, Any]]) -> list[dict[str, str | int]]:
    """The global map is for orientation; only the current chapter needs beats."""
    return [
        {
            "chapter": index + 1,
            "title": str(chapter.get("title", ""))[:60],
            "objective": str(chapter.get("objective", ""))[:160],
            "closing_state": str(chapter.get("closing_state", ""))[:120],
        }
        for index, chapter in enumerate(chapters)
    ]


def draft_story_outline_context(plan: dict[str, Any], theme: str) -> dict[str, Any]:
    """The story bible and global map; a bible that only repeats the theme is not sent again.

    The current chapter's novelty requirement travels in its own packet, so the map omits it.
    """
    story_bible = str(plan.get("story_bible", "")).strip()
    context: dict[str, Any] = {} if not story_bible or theme.strip().startswith(story_bible) else {
        "story_bible": story_bible}
    context["global_chapter_outline"] = compact_draft_chapter_outline(plan.get("chapters", []))
    return context


def draft_dialogue_overall_progress(generated_characters: int, target_characters: int) -> float:
    """Map received spoken text onto the dialogue portion of whole-job progress."""
    fraction = min(1.0, max(0, generated_characters) / max(1, target_characters))
    return round(
        deps.DRAFT_PROGRESS_DIALOGUE_START
        + fraction * (deps.DRAFT_PROGRESS_DIALOGUE_END - deps.DRAFT_PROGRESS_DIALOGUE_START),
        1,
    )


def draft_performance_overall_progress(completed_lines: int, total_lines: int) -> float:
    fraction = min(1.0, max(0, completed_lines) / max(1, total_lines))
    return round(deps.DRAFT_PROGRESS_NOTATION_END + fraction * (99.0 - deps.DRAFT_PROGRESS_NOTATION_END), 1)


def _repeated_exchange_period(texts: list[str]) -> int | None:
    """The period of a short exchange (2-6 utterances) that ends the dialogue and repeats verbatim: at least 12
    utterances and four full rounds, e.g. two casts trading the same two lines (a real local-model loop)."""
    for period in range(2, 7):
        window = max(12, 4 * period)
        tail = texts[-window:]
        if len(tail) == window and len(set(tail[:period])) > 1 and all(
                tail[index] == tail[index - period] for index in range(period, window)):
            return period
    return None


def draft_dialogue_loop_reason(content: str) -> str | None:
    """Detect a model loop without treating isolated dramatic silence as invalid."""
    texts = [
        unicodedata.normalize("NFKC", str(line.get("text", "")))
        for line in parse_dialogue_protocol(content).get("lines", [])
        if str(line.get("text", "")).strip()
    ]
    if len(texts) >= 12 and len(set(texts[-12:])) == 1:
        return f"同じ台詞「{texts[-1][:40]}」が12回連続しました。"
    if len(texts) >= 20:
        tail = texts[-20:]
        most_common = max((tail.count(value) for value in set(tail)))
        if most_common >= 16:
            return "直近20発話のうち16発話以上が同一内容になりました。"
    if period := _repeated_exchange_period(texts):
        return f"同じ{period}発話のやり取りが繰り返されました。"
    normalized_tail = deps.draft_dialogue_signature(str(content)[-8000:])
    if len(normalized_tail) >= 600:
        for unit_length in range(4, 41):
            repeated = re.search(f"(.{{{unit_length}}})\\1{{11,}}", normalized_tail)
            if repeated:
                return "同じ短いパターンが長時間反復されました。"
    return None


def draft_dialogue_prompt_records(lines: list[dict[str, Any]], cast_alias_by_id: dict[str, str]) -> str:
    """Represent immutable dialogue without exposing application IDs."""
    return "\n".join(
        (f"{cast_alias_by_id.get(str(line.get('character_id', '')), '?')}|{line.get('text', '')}" for line in lines)
    )


deps.register(
    __name__,
    [
        "_draft_plan_text",
        "_draft_plan_texts",
        "_normalized_draft_chapter",
        "compact_draft_chapter_outline",
        "draft_story_outline_context",
        "complete_draft_plan",
        "create_draft_plan",
        "draft_dialogue_loop_reason",
        "draft_dialogue_overall_progress",
        "draft_dialogue_prompt_records",
        "draft_reader_introduction",
        "draft_text_cast_context",
        "draft_performance_overall_progress",
        ],
)
