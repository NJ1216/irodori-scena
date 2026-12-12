import { Fragment, useMemo, type ReactNode } from "react";
import type { LinePronunciation } from "../../types";
import { parseAnnotations, scopeRanges } from "../expression/parseAnnotations";
import { atomsOf, segmentsOf, type Atom, type Segment, type TagSpan } from "./annotatedSegments";
import { deliveryLabels, TAG_LIST_GAP } from "../expression/deliveryVocabulary";
import { DeliveryText } from "./DeliveryText";
import { CollapsedExpressionChips, ExpressionChip, type ChipItem } from "./ExpressionChip";
import { RubyText } from "./RubyText";
import { ScopeBand, ScopeMarker } from "./ScopeBand";

const countCodePoints = (value: string) => Array.from(value).length;

type TagItem = { raw: string; entry?: TagSpan["entry"]; reason?: string; labels: string[] | null };

/** A delivery tag is drawn as gold text unless it is a proposed free tag (that one keeps its dashed chip and reason). */
const isDeliveryText = (item: TagItem): item is TagItem & { labels: string[] } => item.labels !== null && item.reason === undefined;

function chipsOf(items: ChipItem[]): ReactNode {
  if (items.length >= 3) return <CollapsedExpressionChips items={items} />;
  if (items.length === 2) {
    return (
      <>
        <ExpressionChip {...items[0]} chain="start" />
        <ExpressionChip {...items[1]} chain="end" />
      </>
    );
  }
  return <ExpressionChip {...items[0]} />;
}

type Draw = { text: string; values: LinePronunciation[]; onEditRuby: (item: LinePronunciation, target: HTMLElement) => void; freeTagReasons?: ReadonlyMap<string, string> };

function drawSegment(segment: Segment, { text, values, onEditRuby, freeTagReasons }: Draw): ReactNode {
  if (segment.kind === "chips") return tagsOf(segment.tags, text, freeTagReasons);
  const piece = text.slice(segment.start, segment.end);
  if (segment.kind === "marker") return <ScopeMarker raw={piece} side={segment.side ?? "open"} />;
  const from = countCodePoints(text.slice(0, segment.start));
  const to = from + countCodePoints(piece);
  const local = values.filter((item) => item.start >= from && item.end <= to).map((item) => ({ ...item, start: item.start - from, end: item.end - from }));
  const body = <RubyText text={piece} values={local} onEdit={onEditRuby} />;
  if (segment.kind === "invalid") return <span data-invalid="true">{body}</span>;
  return segment.kind === "foreign" ? <span className="line-foreign">{body}</span> : body;
}

/** Draws a run of adjacent tags: delivery tags as gold text, and each stretch of the others as chips (a chain of two, a collapse of three or more). */
function tagsOf(tags: TagSpan[], text: string, freeTagReasons?: ReadonlyMap<string, string>): ReactNode {
  const items: TagItem[] = tags.map((tag) => {
    const raw = text.slice(tag.start, tag.end);
    return { raw, entry: tag.entry, reason: freeTagReasons?.get(raw.slice(1, -1)), labels: deliveryLabels(raw.slice(1, -1)) };
  });
  const out: ReactNode[] = [];
  let stretch: ChipItem[] = [];
  const flush = () => {
    if (stretch.length > 0) out.push(<Fragment key={out.length}>{chipsOf(stretch)}</Fragment>);
    stretch = [];
  };
  for (const item of items) {
    if (!isDeliveryText(item)) {
      stretch.push({ raw: item.raw, entry: item.entry, reason: item.reason });
      continue;
    }
    flush();
    out.push(<DeliveryText key={out.length} raw={item.raw} labels={item.labels} hover={`${item.labels.join(TAG_LIST_GAP)}  ${item.raw.slice(1, -1)}`} />);
  }
  flush();
  return <>{out}</>;
}

/** Draws the pieces, wrapping runs that share a scope at this depth in one band; deeper scopes nest inside it. */
function drawLevel(atoms: Atom[], depth: number, draw: Draw): ReactNode[] {
  const out: ReactNode[] = [];
  let index = 0;
  while (index < atoms.length) {
    const range = atoms[index].scopes[depth];
    let end = index + 1;
    while (range && end < atoms.length && atoms[end].scopes[depth] === range) end++;
    out.push(
      <Fragment key={index}>
        {range ? (
          <ScopeBand scope={range.scope} enclosing={atoms[index].scopes.slice(0, depth + 1).map((enclosing) => enclosing.scope)}>
            {drawLevel(atoms.slice(index, end), depth + 1, draw)}
          </ScopeBand>
        ) : (
          drawSegment(atoms[index].segment, draw)
        )}
      </Fragment>,
    );
    index = end;
  }
  return out;
}

/**
 * The line text as the editor draws it: plain text with ruby readings, tags as chips (v5 models), scopes as bands under their text, and annotations the model does not understand dimmed.
 * Every piece is derived from the raw text; pronunciations stay in raw code-point coordinates, and one that spans a chip or a scope marker is left undrawn.
 */
export function AnnotatedText({ text, values, expressionControl, onEditRuby, freeTagReasons }: { text: string; values: LinePronunciation[]; expressionControl: "emoji" | "tags"; onEditRuby: (item: LinePronunciation, target: HTMLElement) => void; freeTagReasons?: ReadonlyMap<string, string> }) {
  const atoms = useMemo(() => {
    const spans = parseAnnotations(text, expressionControl);
    return atomsOf(segmentsOf(spans, expressionControl === "tags" ? text : undefined), scopeRanges(spans, text.length));
  }, [text, expressionControl]);
  if (atoms.every((atom) => atom.segment.kind === "text")) return <RubyText text={text} values={values} onEdit={onEditRuby} />;
  return <>{drawLevel(atoms, 0, { text, values, onEditRuby, freeTagReasons })}</>;
}
