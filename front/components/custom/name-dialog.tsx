"use client";

import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/** What to ask: a name or a path, in place of the browser's `prompt()`. */
export type NamePrompt = {
  title: string;
  label: string;
  /** Pre-filled, and selected up to its extension. */
  value?: string;
  description?: string;
  confirm: string;
  /** An empty answer is valid (a move to the root). */
  allowEmpty?: boolean;
  onSubmit: (value: string) => void;
};

export function NameDialog({
  prompt,
  onClose,
}: {
  prompt: NamePrompt | null;
  onClose: () => void;
}) {
  return (
    <Dialog open={prompt !== null} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="sm:max-w-md">
        {/* Keyed so each question starts from its own value. */}
        {prompt && (
          <NameForm
            key={`${prompt.title}:${prompt.value ?? ""}`}
            prompt={prompt}
            onClose={onClose}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function NameForm({
  prompt,
  onClose,
}: {
  prompt: NamePrompt;
  onClose: () => void;
}) {
  const id = useId();
  const [value, setValue] = useState(prompt.value ?? "");
  const answer = value.trim();
  const valid = prompt.allowEmpty || answer !== "";

  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (!valid) return;
        onClose();
        prompt.onSubmit(answer);
      }}
    >
      <DialogHeader>
        <DialogTitle>{prompt.title}</DialogTitle>
        {prompt.description && (
          <DialogDescription>{prompt.description}</DialogDescription>
        )}
      </DialogHeader>
      <div className="grid gap-1.5">
        <Label htmlFor={id}>{prompt.label}</Label>
        <Input
          id={id}
          value={value}
          autoFocus
          autoComplete="off"
          onChange={(e) => setValue(e.target.value)}
          onFocus={(e) => {
            // "rapport.docx": select "rapport", the part one usually changes.
            const dot = e.target.value.lastIndexOf(".");
            e.target.setSelectionRange(
              0,
              dot > 0 ? dot : e.target.value.length
            );
          }}
        />
      </div>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Annuler
        </Button>
        <Button type="submit" disabled={!valid}>
          {prompt.confirm}
        </Button>
      </DialogFooter>
    </form>
  );
}
