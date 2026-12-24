"""Finite forward-only dialogue execution with separate line/scene acceptance."""
from __future__ import annotations

from server.registry import deps
from server.modules import draft_packet_budget, draft_schedule
from server.modules.draft_dialogue_diagnostics import write_forward_pipeline
from server.modules import draft_scene_settlement as settlement
from server.modules.draft_dialogue_prompt import CHAPTER_LATEST_POINTER, LATER_CHAPTER_START
from server.modules.draft_single_stage import apply_single_stage_header
from server.modules.ollama_context import DraftContextError


class DraftDialogueRun:
    # Scenes per call the yield profile has learned; the first call still writes one scene (docs/notes/ai-draft-pipeline.md).
    learned_batch = 1

    def __init__(self, job_id, request, characters, plan, developments, planned_targets,
                 capability, cast_context, aliases, debug_directory, seed, maximum_batch=None):
        self.job_id, self.request, self.characters = job_id, request, characters
        self.plan, self.chapters = plan, plan["chapters"]
        self.developments, self.pending = developments, [list(items) for items in developments]
        self.planned_targets, self.capability = planned_targets, capability
        self.cast_context, self.aliases = cast_context, aliases
        self.debug_directory, self.seed = debug_directory, seed
        self.token_budget = int(capability["outputTokenLimit"])
        self.max_block = int(capability["maxChunkCharacters"])
        self.target = draft_packet_budget.duration_character_target(request)
        structured = deps.draft_schema_batching_available(request)
        # The route's batch limit (docs/notes/ai-draft-pipeline.md): six on the measured Anthropic route, else 3 or 1.
        self.maximum_batch = maximum_batch or (draft_schedule.STRUCTURED_BATCH if structured else 1)
        profile = deps.draft_performance_profile(request, self.maximum_batch)
        schedule = draft_schedule.planned_call_budget(
            len(planned_targets), structured=structured, learned_batch=profile["batch"],
            maximum_batch=self.maximum_batch)
        self.primary_limit = schedule["primary"]
        self.reserve_limit = schedule["reserve"]
        self.predicted_calls, self.call_limit = schedule["predicted"], schedule["hardCap"]
        self.initial_call_limit = self.call_limit
        self.coverage_limit, self.recovery_limit = schedule["coverage"], schedule["recovery"]
        self.ending_limit = schedule["ending"]
        self.used_primary = self.used_reserve = 0
        self.calls = self.accepted = self.failed_calls = 0
        self.used_coverage = self.used_recovery = self.used_ending = 0
        self.batch_size, self.learned_batch = 1, schedule["batch"]
        self.completed: list[str] = []
        self.processed: set[str] = set()
        self.finalized_incomplete: set[str] = set()
        self.attempted: set[str] = set()
        self.attempt_counts: dict[str, int] = {}
        self.ending_source = next(reversed(planned_targets))
        ordered = list(planned_targets)
        self.coverage_queue = ordered[:-1]
        self.recovery_queue: list[str] = []
        self.ending_pending = True
        self.queue_kind = "coverage"
        self.source_characters: dict[str, int] = {}
        self.partial_continuation = False
        self.planned_shares: dict[str, int] = {}
        self.inferred_complete: dict[str, str] = {}
        self.reopened: set[str] = set()
        # Diagnostics and the copy guard (docs/notes/ai-draft-pipeline.md, copies late in a long job).
        self.copy_notice = self.sent_notice = False
        self.copy_continuations = self.capped_calls = self.ending_copy_refunds = 0
        self.stop_reason = ""
        self.evidence: list[dict] = []
        self.prior_texts: list[str] = []
        self.source_chapters = {item.split("|", 1)[0]: index for index, items in enumerate(developments)
                                for item in items}
        self.drafted = [{"index": index, "chapter": chapter, "dialogue": {"lines": []}, "spoken": 0,
                         "discarded_duplicates": 0, "target": 0} for index, chapter in enumerate(self.chapters)]
        names = [str(item["name"]).strip() for item in characters]
        self.name_to_id = {name: str(item["id"]) for item, name in zip(characters, names) if names.count(name) == 1}
        self.name_to_id.update({alias: cast_id for cast_id, alias in aliases.items()})
        self.names_by_id = {str(item["id"]): str(item["name"]).strip() for item in characters}

    def execute(self):
        deps.update_draft_job(self.job_id, predictedCalls=self.predicted_calls, hardCallCap=self.call_limit,
                             plannedDialogueCalls=self.call_limit,
                             plannedPrimaryCalls=self.primary_limit, plannedReserveCalls=self.reserve_limit,
                             usedPrimaryCalls=0, usedReserveCalls=0,
                             initialDialogueBatchSize=1, maximumDialogueBatchSize=self.maximum_batch,
                             usedDialogueBatchSizes=[], dialogueBatchHistory=[], dialogueBatchShrinkReasons=[],
                             developmentAcceptance={}, retryInputTokens=0)
        try:
            while self.has_work() and self.calls < self.call_limit:
                deps._raise_if_draft_cancelled(lambda: deps.draft_cancel_requested(self.job_id))
                if not self.step():
                    break
            if self.has_work() and self.calls >= self.call_limit:
                self.stop_reason = "dialogue_budget_exhausted"
        finally:
            self.write_diagnostics()
        return self.drafted, self.completion_reasons()

    def completion_reasons(self):
        incomplete = any(self.pending) or bool(self.finalized_incomplete)
        # A transient empty/repeated response may be followed by a successful
        # final call. Do not expose that stale attempt result as a job warning.
        if not incomplete:
            self.stop_reason = ""
        reasons = [self.stop_reason]
        if incomplete:
            reasons.append("incomplete_developments")
        return ",".join(filter(None, reasons))

    def has_work(self):
        return bool(self.coverage_queue or self.recovery_queue or self.ending_pending)

    def select(self):
        if not hasattr(self, "coverage_queue"):
            ordered = [item.split("|", 1)[0] for items in self.pending for item in items]
            self.ending_source = ordered[-1]
            self.coverage_queue, self.recovery_queue = ordered[:-1], []
            self.ending_pending, self.queue_kind = True, "coverage"
            self.developments = self.pending
        if self.recovery_queue and self._continuation_allowed() and (settlement.completion_first(self) or self.accepted < max(
                0, self.target - self.planned_targets[self.ending_source])):
            # Forward only: an unfinished scene continues right after its attempt, while it is still the latest
            # accepted dialogue, never after later scenes were written (docs/notes/ai-draft-pipeline.md).
            self.queue_kind = "recovery"
            sources = [self.recovery_queue[0]]
        elif self.coverage_queue:
            self.recovery_queue.clear()
            self.queue_kind = "coverage"
            sources = self.coverage_queue[:self.batch_size]
        else:
            self.recovery_queue.clear()
            self.queue_kind = "ending"
            sources = [self.ending_source]
        selected = [item for items in self.developments for item in items
                    if item.split("|", 1)[0] in sources]
        targets = self.source_shares(sources)
        requested = min(self.max_block, sum(targets.values()))
        targets = deps.allocate_source_targets(sources, requested, targets)
        return selected, sources, sum(targets.values()), targets

    def _scale_call_limit(self, piece_characters):
        """A small context means more calls, never a shorter script (owner intent 2026-12-11): once calls are
        context-sized, the cap follows the remaining characters in pieces of the recent yield, within
        draft_schedule.PIECE_CALL_CAP_FACTOR times the initial cap; the extra calls also widen the piece reserve.
        ai_job_046601523641 (8,192) needed about 70 pieces under a cap of 54 set before the job."""
        if piece_characters is None:  # not a context-sized call
            return
        yields = self.__dict__.setdefault("piece_yields", [])
        yields.append(piece_characters)
        recent = yields[-draft_schedule.PIECE_YIELD_WINDOW:]
        initial = self.__dict__.setdefault("initial_call_limit", self.call_limit)
        limit = draft_schedule.piece_call_limit(
            self.call_limit, initial, calls=self.calls, remaining=self.target - self.accepted,
            piece=sum(recent) / len(recent), ending=self.ending_limit)
        if limit > self.call_limit:
            self.reserve_limit += limit - self.call_limit
            self.call_limit = limit
            deps.update_draft_job(self.job_id, hardCallCap=limit, plannedDialogueCalls=limit,
                                  plannedReserveCalls=self.reserve_limit)

    def _continuation_allowed(self):
        """The ending's planned calls stay free: a continuation is not started when only they are left."""
        reserved = getattr(self, "ending_limit", 0) if getattr(self, "ending_pending", False) else 0
        limit = getattr(self, "call_limit", None)
        return limit is None or limit - self.calls > reserved

    def source_shares(self, sources):
        """The selected sources' part of the remaining duration budget (docs/notes/ai-draft-pipeline.md): the first
        scene must not take the whole script's characters, and the ending keeps its planned share. An overrun is
        absorbed by the band's headroom (up to 70 s/min) first and only then by the unwritten middle scenes."""
        ending = self.ending_source
        middle = [source for source in dict.fromkeys([*sources, *self.coverage_queue, *self.recovery_queue])
                  if source != ending]
        outstanding = {source: max(80, self.planned_targets.get(source, 0) - self.source_characters.get(source, 0))
                       for source in [*middle, ending]}
        reserve = outstanding[ending] if self.ending_pending or ending in sources else 0
        center, upper = (draft_packet_budget.remaining_character_target(
            self.drafted, self.request, self.accepted, self.target, seconds_per_minute=seconds) - self.accepted - reserve
            for seconds in (draft_packet_budget.CENTER_SECONDS_PER_MINUTE, draft_packet_budget.UPPER_SECONDS_PER_MINUTE))
        planned_middle = sum(outstanding[source] for source in middle)
        budget = max(80 * len(middle), center, min(planned_middle, upper))
        if settlement.completion_first(self):  # an overrun never shrinks a scene still to come, the climax above all
            budget = max(budget, planned_middle)
        shares = {**deps.allocate_source_targets(middle, budget, outstanding), ending: outstanding[ending]}
        # A shortfall raises a scene's request only up to the planned per-scene capacity, and never the ending's.
        capacity = draft_schedule.development_capacity(self.max_block)
        ceilings = {source: outstanding[source] if source == ending else max(outstanding[source], capacity)
                    for source in sources}
        return {source: max(80, min(shares[source], ceilings[source])) for source in sources}

    def generate(self, selected, sources, requested, targets, chapter_index):
        from server.modules.draft_forward_job import _packet_context
        chapter = _packet_context(self.chapters, selected, self.source_chapters)
        final_source = next(reversed(self.planned_targets))
        for item in chapter:
            item["final_conclusion"] = any(beat.split("|", 1)[0] == final_source for beat in item["beats"])
        continuation = bool(set(sources) & self.attempted)
        self.partial_continuation |= continuation
        notice, self.copy_notice = self.copy_notice, False
        self.sent_notice = notice
        self.copy_continuations += int(notice)
        message = f"第{chapter_index + 1}章・場面{sources[0].split('.')[-1]}を" + (
            "途中まで受理、続きを生成中" if continuation else "生成中")
        # A short draft's first call also writes the outline; its continuation is an ordinary dialogue call.
        single_stage = self.plan.get("_single_stage") is True and not self.attempted
        deps.begin_draft_llm_call(self.job_id, phase="dialogue", message=message,
            currentChunk=self.calls, dialogueAttempt=self.calls, requestedCharacters=requested,
            currentChunkTargetCharacters=requested)
        return deps.generate_draft_dialogue(
            self.request, cast_context=deps.draft_dialogue_cast_context(self.cast_context), plan=self.plan, chapter=chapter,
            chapter_index=chapter_index, requested_characters=requested,
            remaining_characters=max(0, self.target - self.accepted),
            accepted_dialogue=deps.accepted_draft_context(self.drafted),
            continuity_state=self.continuity_state(chapter_index), token_budget=self.token_budget,
            completion_ledger=deps.draft_completion_ledger(self.chapters, self.developments, self.pending, self.completed),
            cast_alias_by_id=self.aliases, debug_response_path=self.debug_directory / f"dialogue-{self.calls:02d}.txt",
            on_progress=deps.draft_stream_progress_reporter(self.job_id, self.accepted, self.aliases, self.target, message),
            should_cancel=lambda: deps.draft_cancel_requested(self.job_id), job_id=self.job_id,
            source_targets=targets, benchmark_seed=self.seed, single_stage=single_stage,
            **({"copy_notice": True} if notice else {}))

    def continuity_state(self, chapter_index):
        """Where the chapter stands, without its lines: they are the history's last lines, and repeating them right
        before the packet as "this scene's latest lines" was what the copied responses of ai_job_1f0566e3280f began
        with (dialogue-53, dialogue-59)."""
        if self.drafted[chapter_index]["dialogue"]["lines"]:
            return CHAPTER_LATEST_POINTER
        return LATER_CHAPTER_START if chapter_index else ""

    def step(self):
        from server.modules.draft_forward_job import _normalize, _store_candidate
        selected, sources, requested, targets = self.select()
        chapter_index = self.source_chapters[sources[0]]
        self.calls += 1
        self.stop_reason = ""  # the last call's outcome: a recovered copy-only or failed call does not label the job
        if self.queue_kind == "coverage":
            self.used_coverage += 1
        elif self.queue_kind == "recovery":
            self.used_recovery += 1
        else:
            self.used_ending += 1
        if self.used_primary < self.primary_limit:
            self.used_primary += 1
        else:
            self.used_reserve += 1
        raw, failure = {"lines": []}, ""
        try:
            raw, failure = self.generate(selected, sources, requested, targets, chapter_index)
        except deps.GenerationCancelled:
            self.stop_reason = "cancelled"
            raise
        except DraftContextError as error:
            failure = "draft_context_insufficient"
            raw["_error"] = str(error)
        except Exception as error:
            failure = "draft_transport_failed" if isinstance(error, deps.TransportFailure) else "dialogue_call_failures"
        if raw.get("_single_stage_header"):
            apply_single_stage_header(self.plan, raw["_single_stage_header"])
            deps.update_draft_job(self.job_id, title=str(self.plan.get("title", "")).strip() or "生成台本")
        sources = raw.get("_requested_sources", sources)
        self.attempted.update(sources)
        self.processed.update(sources)
        for source in sources:
            self.attempt_counts[source] = self.attempt_counts.get(source, 0) + 1
        # The context fitted a smaller piece than the scenes' shares (draft_history_fit, draft_call_fit).
        capped = raw.get("_requested_characters", requested) < requested
        self.capped_calls += int(capped)
        requested = raw.get("_requested_characters", requested)
        candidate, discarded = _normalize(raw, permitted=set(self.aliases), name_to_id=self.name_to_id,
            chapter_index=chapter_index, prior_texts=self.prior_texts, limit=self.max_block)
        if raw.get("_contract_mode", "legacy") == "legacy":
            for line in candidate["lines"]:
                if not line.get("development_id"):
                    line["development_id"] = sources[0]
        positions = {source: index for index, source in enumerate(sources)}
        candidate["lines"] = [line for line in candidate["lines"] if line.get("development_id") in positions]
        sequence = [positions[line["development_id"]] for line in candidate["lines"]]
        reordered = any(a > b for a, b in zip(sequence, sequence[1:]))
        candidate["lines"].sort(key=lambda line: positions[line["development_id"]])
        discarded += settlement.drop_ending_repeats(self, candidate)  # counted like the duplicate filter's drops
        settlement.settle_by_repeat(self, candidate, raw, failure)
        completion = set(raw.get("_completed_sources", [])) | {
            line.get("development_id") for line in raw.get("lines", []) if line.get("source_complete") is True}
        owned = ({line["development_id"] for line in candidate["lines"]}
                 if deps.dialogue_has_semantic_content(candidate) else set()) | set(self.source_characters)
        completed = self._settle(sources, completion & owned & set(sources), raw, candidate, targets, discarded,
                                 requested if capped else 0)
        self._refund_ending_copies(sources, candidate, discarded, failure)
        exhausted = {source for source in sources if self.attempt_counts.get(source, 0) >= 2} - completed
        self.finalized_incomplete.update(exhausted)
        self.completed.extend(source for source in sources if source in completed and source not in self.completed)
        new_characters = deps.spoken_dialogue_count(candidate)
        missing = [source for source in sources if source not in completed]
        self.record(raw, sources, requested, targets, candidate, missing, failure, discarded, reordered)
        self.evidence[-1].update(capped=capped, copyNotice=self.sent_notice)
        # A response mostly made of copies of accepted lines: the next call says so (a byte-identical retry wrote the
        # same copies again in ai_job_1f0566e3280f, calls 22-23, 46-47, 48-49, 59-60).
        self.copy_notice = not failure and settlement.repetition_dominated(discarded, len(candidate["lines"]))
        if not candidate["lines"] or not deps.dialogue_has_semantic_content(candidate):
            return self._reject(sources, completed, discarded, failure)
        # Completion survives rejection of repeated or malformed sibling lines.
        self.accepted += new_characters
        for line in candidate["lines"]:
            source = line["development_id"]
            self.source_characters[source] = self.source_characters.get(source, 0) + len(line["text"])
        self.prior_texts.extend(line["text"] for line in candidate["lines"])
        _store_candidate(self.drafted, candidate, self.source_chapters, chapter_index, discarded)
        order = {source: index for index, source in enumerate(self.planned_targets)}
        for item in self.drafted:
            item["dialogue"]["lines"].sort(key=lambda line: order.get(line.get("development_id"), len(order)))
            deps.resequence_draft_dialogue(item["dialogue"], item["index"])
        reasons = self.evidence[-1].get("shrinkReasons", []) if self.evidence else []
        deps.record_draft_yield(
            self.request, requested=requested, accepted=new_characters,
            requested_developments=len(sources), completed_developments=len(completed),
            batch_size=len(sources), truncated="truncated_response" in reasons,
            repeated="repetition" in reasons, transport_failed=bool(failure),
            section="ending" if self.queue_kind == "ending" else ("intro" if self.calls == 1 else "body"))
        self._resolve_attempt(sources, completed, useful=True, requested=targets)
        scale = capped and raw.get("_context_capped") and not settlement.settled_by_repeat_now(self)
        self._scale_call_limit(new_characters if scale else None)
        self.publish()
        return self.has_work()

    def _reject(self, sources, completed, discarded, failure):
        """A response without a usable line. One whose every line repeated earlier dialogue gets the scene's one
        continuation (the output was unusable, so nothing usable is regenerated); any other finalizes the scene."""
        self.failed_calls += 1
        copies = bool(discarded) and not failure
        if not copies:
            self.finalized_incomplete.update(source for source in sources if source not in completed)
        self._resolve_attempt(sources, completed, useful=copies)
        if failure or not settlement.settled_by_repeat_now(self):  # an ending settled by a repeat finishes normally
            self.stop_reason = failure or "draft_no_usable_output"
        self.publish()
        return self.has_work()

    def _settle(self, sources, completed, raw, candidate, targets, discarded, piece=0):
        """The reported scenes, less those a repeat-dominated response only claimed (or a context-sized piece claimed
        before its scene holds 70% of its share), plus those finished by draft_scene_settlement's rules. `piece` is
        the characters a context-sized call was fitted to (0: not fitted). Such a piece that wrote new lines does not
        use up one of its scene's two attempts (a small context means more calls, not a shorter script), within
        settlement.piece_refund_limit per scene and the reserve per job; a scene, the ending too, that holds its share
        after a piece is finished."""
        for source in sources:
            self.planned_shares.setdefault(source, int(targets.get(source, 0) or 0))
        new = settlement.new_characters_by_source(candidate["lines"])
        cut = raw.get("_finish_reason") == "length"  # still writing when the output limit ended it
        dominated = settlement.repetition_dominated(discarded, len(candidate["lines"]))
        reopened = settlement.reopened_by_repetition(completed, new, targets, dominated)
        written = {source: self.source_characters.get(source, 0) + new.get(source, 0) for source in sources}
        piece_open = {source for source in completed
                      if written[source] < settlement.PIECE_COMPLETE_RATIO * self.planned_shares[source]} if piece else set()
        settled = settlement.settled_by_repeat_now(self)  # owner decision B: nothing is refunded for the ending
        self.refunded_now = self._refund_pieces(sources, new, piece) if piece and not settled else set()
        if piece:
            completed = completed | {source for source in sources
                                     if written[source] >= self.planned_shares[source] > 0 and new.get(source)}
        inferred = settlement.inferred_completion(
            sources, completed, ending=self.ending_source,
            written_sources={str(line.get("development_id", "")) for line in raw.get("lines", [])},
            written=written, shares={} if cut and not piece else self.planned_shares, reopened=reopened | piece_open)
        inferred = inferred if piece else settlement.without_unread_endings(self, inferred)
        self.reopened.update(reopened)
        self.inferred_complete.update(inferred)
        return settlement.settle_ending_call(self, sources, (completed - reopened - piece_open) | set(inferred),
                                             candidate["lines"], piece=piece, dominated=dominated)

    def _refund_ending_copies(self, sources, candidate, discarded, failure):
        """The ending must be written: a response of only copies of accepted lines, or mostly copies (more lines
        dropped than kept), does not use up one of its two attempts, twice per job (ai_job_1f0566e3280f: both D8.6
        attempts were copies; ai_job_ef3fa871c88f: both kept 3 and 1 of 87 and 61 lines, so no ending was written)."""
        unusable = (not candidate["lines"] or not deps.dialogue_has_semantic_content(candidate)
                    or settlement.repetition_dominated(discarded, len(candidate["lines"])))
        if (unusable and discarded and not failure and self.ending_source in sources
                and self.ending_source not in getattr(self, "refunded_now", set())  # a piece already did not count
                and not settlement.settled_by_repeat_now(self)  # owner decision B: the ending is finished
                and self.ending_copy_refunds < settlement.ENDING_COPY_REFUNDS):
            self.ending_copy_refunds += 1
            self.attempt_counts[self.ending_source] -= 1

    def _refund_pieces(self, sources, new, piece):
        """The sources whose context-sized piece does not count as an attempt this call."""
        refunds, refunded = self.__dict__.setdefault("piece_refunds", {}), set()
        limit = getattr(self, "reserve_limit", None)
        for source in sources:
            allowed = settlement.piece_refund_limit(self.planned_shares[source], piece)
            # The job-wide reserve bounds the middle scenes' pieces only: the ending keeps its own per-scene limit,
            # so pieces of earlier scenes cannot leave it unwritten (ai_job_046601523641: 31 of 31 refunds were used
            # by D6.3, and the 360-character ending stopped after two pieces of 70 and 48 characters).
            middle = sum(count for key, count in refunds.items() if key != self.ending_source)
            if new.get(source) and refunds.get(source, 0) < allowed and (
                    limit is None or source == self.ending_source or middle < limit):
                refunds[source] = refunds.get(source, 0) + 1
                self.attempt_counts[source] -= 1
                refunded.add(source)
        return refunded

    def _resolve_attempt(self, sources, completed, *, useful, requested=None):
        for source in sources:
            if source in self.coverage_queue:
                self.coverage_queue.remove(source)
            if source in self.recovery_queue:
                self.recovery_queue.remove(source)
            if source == self.ending_source:
                if source in completed or not useful or self.attempt_counts[source] >= 2:
                    self.ending_pending = False
                continue
            if source not in completed and useful and self.attempt_counts[source] <= 1:
                # A partly written scene is not continued behind a later one; a skipped scene (no lines) still is.
                # A scene that already holds its requested characters is not continued either: the reserve call
                # fills a shortfall, and continuing it only overran the band (ai_job_902a6e7c4086 D3.1).
                written = self.source_characters.get(source, 0)
                share = getattr(self, "planned_shares", {}).get(source) or (requested or {}).get(source, written + 1)
                full = written >= share and not settlement.completion_first(self)
                if written and (self._later_source_written(source) or full):
                    self.finalized_incomplete.add(source)
                else:
                    self.recovery_queue.append(source)
        self.pending = [[item for item in items
                         if item.split("|", 1)[0] not in self.completed
                         and item.split("|", 1)[0] not in self.finalized_incomplete]
                        for items in self.developments]

    def _later_source_written(self, source):
        """A later scene already has accepted lines, so continuing this one would write behind it."""
        order = list(self.planned_targets)
        later = order[order.index(source) + 1:] if source in order else []
        return any(self.source_characters.get(item, 0) > 0 for item in later)

    def record(self, raw, sources, requested, targets, candidate, missing, failure, discarded, reordered):
        from server.modules.draft_forward_job import _batch_shrink_reasons
        reasons = _batch_shrink_reasons(raw, failure or "", missing, discarded, reordered)
        healthy = raw.get("_contract_mode") == "schema" and not reasons
        # A healthy response grows the batch by one (a healthy first call straight to the learned size); a problem
        # resets it to one, from where it grows by one again.
        grown = max(self.batch_size + 1, self.learned_batch if self.calls == 1 else 1)
        self.batch_size = min(self.maximum_batch, grown) if healthy else 1
        budget = self.capability.get("lastCall", {})
        evidence = {**budget, "call": self.calls, "sources": sources, "batchSize": len(sources),
                    "requested": requested, "accepted": deps.spoken_dialogue_count(candidate),
                    "sourceRequestedCharacters": targets, "pendingSources": missing,
                    "completedSources": [source for source in sources if source not in missing],
                    "mode": raw.get("_contract_mode", "legacy"), "shrinkReasons": reasons,
                    "extractedLines": len(raw.get("lines", [])), "acceptedLines": len(candidate["lines"]),
                    "manifest": raw.get("_manifest", []), "discardedLines": discarded,
                    "finishReason": raw.get("_finish_reason"), "failed": failure or "",
                    "error": raw.get("_error", ""),
                    "providerOutputTokens": raw.get("_provider_output_tokens"),
                    "budgetShrinkReasons": budget.get("shrinkReasons", []),
                    "historyOmittedLines": self.capability.get("historyStart", 0)}
        self.evidence.append(evidence)
        if raw.get("_finish_reason") == "missing_terminal_event":
            self.stop_reason = "stream_interrupted"
        with deps.DRAFT_JOBS_LOCK:
            job = deps.DRAFT_JOBS[self.job_id]
            job["usedDialogueBatchSizes"].append(len(sources))
            job["dialogueBatchHistory"].append(evidence)
            job["dialogueBatchShrinkReasons"] = list(dict.fromkeys(job["dialogueBatchShrinkReasons"] + reasons))
            job["developmentAcceptance"].update({source: "pending" if source in missing else "accepted" for source in sources})

    def publish(self):
        ending = (self.plan.get("_author_ending") or {}).get("id") or self.ending_source
        ending_completed = ending in self.completed
        story_completed = ending_completed and not self.finalized_incomplete
        deps.update_draft_job(self.job_id, completedBlocks=len(self.completed), completedDevelopments=len(self.completed),
            completedChunks=self.calls, completedChapters=sum(all(item.split("|", 1)[0] in self.completed for item in items)
                                  for items in self.developments),
            acceptedCharactersTotal=self.accepted, actualCharacters=self.accepted, failedDialogueCalls=self.failed_calls,
            usedPrimaryCalls=self.used_primary, usedReserveCalls=self.used_reserve,
            processedDevelopments=len(self.processed),
            estimatedGeneratedCharacters=None, receivedCharacters=0,
            usedCoverageCalls=self.used_coverage, usedRecoveryCalls=self.used_recovery,
            usedEndingCalls=self.used_ending, endingAttempted=self.attempt_counts.get(self.ending_source, 0) > 0,
            endingCompleted=ending_completed, storyCompleted=story_completed,
            authorEndingCompleted=ending_completed, partialContinuationUsed=self.partial_continuation)
        deps.advance_draft_progress(
            self.job_id, generated_characters=self.accepted,
            overall_progress=deps.draft_dialogue_overall_progress(self.accepted, self.target),
        )

    def write_diagnostics(self):
        write_forward_pipeline(self)
