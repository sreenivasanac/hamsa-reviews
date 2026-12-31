import { useEffect, useEffectEvent, useState } from "react";
import { useLocation, useNavigationType } from "react-router";

const TYPING_MS = 300;

/** The text of a search field whose value lives in the address. It is written there after a pause, into the address as it is by then, so a filter
 * chosen in the meantime stays; Back and Forward drop what was half typed. */
export function useTyped(value: string, write: (text: string) => void) {
  const [text, setText] = useState(value);
  const { key } = useLocation();
  const how = useNavigationType();
  const commit = useEffectEvent(() => { if (text !== value) write(text); });
  const back = useEffectEvent(() => { if (how === "POP") setText(value); });
  useEffect(() => setText(value), [value]);
  useEffect(() => back(), [key]);
  useEffect(() => {
    const timer = setTimeout(() => commit(), TYPING_MS);
    return () => clearTimeout(timer);
  }, [text]);
  return [text, setText] as const;
}
