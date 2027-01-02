import { useState } from "react";
import "./Flash.css";

/** A number that turns marigold for a moment when it changes. Not when it first appears. */
export function Flash({ value }: { value: string | number }) {
  const [shown, setShown] = useState({ value, times: 0 });
  if (shown.value !== value) setShown({ value, times: shown.times + 1 });
  return <b key={shown.times} className={shown.times ? "flash on" : "flash"}>{value}</b>;
}
