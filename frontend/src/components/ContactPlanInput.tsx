/**
 * @module components/ContactPlanInput
 * @description Paste or edit a contact plan (JSON) to replace the random contacts.
 *
 * Accepts either a list of contacts or `{ "contacts": [...] }` (the format of
 * `scripts/make_orbital_plan.py`). The text is only sent when it parses; the
 * server checks node ids and time windows and reports problems on Run.
 */

import { useState } from "react";
import { Textarea, Button } from "@omega-os/ui";
import type { ContactPlanEntry } from "../types";
import { parseContactPlan } from "./contactPlan";

interface Props {
  /** Current plan in the simulation config (null when contacts are random). */
  plan: ContactPlanEntry[] | null | undefined;
  /** Called with the parsed plan, or null to go back to random contacts. */
  onChange: (plan: ContactPlanEntry[] | null) => void;
}

export default function ContactPlanInput({ plan, onChange }: Props) {
  const [text, setText] = useState(plan ? JSON.stringify(plan, null, 1) : "");
  const [error, setError] = useState<string | null>(null);

  const update = (value: string) => {
    setText(value);
    const parsed = parseContactPlan(value);
    setError(parsed.error);
    onChange(parsed.plan);
  };

  return (
    <div className="flex flex-col gap-2">
      <Textarea
        label="Contacts (JSON)"
        placeholder='[{"node_a":"node-0","node_b":"node-1","start":100,"end":400,"delay_s":1}]'
        rows={5}
        value={text}
        onChange={(e) => update(e.target.value)}
      />
      <p className={error ? "text-xs text-red-400" : "text-xs text-ot-muted"}>
        {error ??
          (plan
            ? `${plan.length} contacts. Random contacts are off.`
            : "Empty: contacts are generated randomly. Required by the CGR router.")}
      </p>
      {plan && (
        <Button variant="ghost" size="sm" onClick={() => update("")}>
          Clear plan
        </Button>
      )}
    </div>
  );
}
