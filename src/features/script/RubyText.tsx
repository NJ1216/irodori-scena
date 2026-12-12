/* eslint-disable react-hooks/immutability -- Ruby tokens are laid out by one pass over the pronunciations, advancing a cursor. */
import { Fragment } from "react";
import type { LinePronunciation } from "../../types";
import { codePoints } from "./linePronunciations";
import { clamp } from "../shared/number";

function RubyToken({ item, base, onEdit }: { item: LinePronunciation; base: string; onEdit: (item: LinePronunciation, target: HTMLElement) => void }) {
  const naturalCapacity = Math.max(1, codePoints(base).length * 2);
  const readingLength = Math.max(1, codePoints(item.reading).length);
  const scale = clamp(naturalCapacity / readingLength, 2 / 3, 1);
  const readingStyle = {
    "--ruby-scale": scale,
    "--ruby-layout-width": `${readingLength * scale}em`,
  } as React.CSSProperties;
  return (
    <ruby
      data-pronunciation-id={item.id}
      onClick={(event) => {
        event.stopPropagation();
        onEdit(item, event.currentTarget);
      }}
    >
      <span className="ruby-base">{base}</span>
      <rt contentEditable={false}>
        <span className="ruby-reading" style={readingStyle}>
          {item.reading}
        </span>
      </rt>
    </ruby>
  );
}

export function RubyText({ text, values, onEdit }: { text: string; values: LinePronunciation[]; onEdit: (item: LinePronunciation, target: HTMLElement) => void }) {
  const points = codePoints(text);
  let cursor = 0;
  return (
    <>
      {values.map((item) => {
        const plain = points.slice(cursor, item.start).join("");
        const base = points.slice(item.start, item.end).join("");
        cursor = item.end;
        return (
          <Fragment key={item.id}>
            {plain}
            <RubyToken item={item} base={base} onEdit={onEdit} />
          </Fragment>
        );
      })}
      {points.slice(cursor).join("")}
    </>
  );
}
