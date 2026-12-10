"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { format } from "date-fns";
import { useState, useTransition } from "react";
import { useForm } from "react-hook-form";
import { DateTimeInput } from "@/components/custom/date-time-input";
import { Button } from "@/components/ui/button";
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { createReminder } from "@/lib/actions";
import {
  type ReminderInput,
  reminderSchema,
  toBackendDatetime,
} from "@/lib/schemas";

/** A reminder only its author sees, from the selected calendar day. */
export function ReminderSheet({
  open,
  onOpenChange,
  day,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  day?: Date;
}) {
  // SheetContent unmounts when closed, so each opening starts a fresh form.
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="overflow-y-auto">
        <ReminderForm day={day} onDone={() => onOpenChange(false)} />
      </SheetContent>
    </Sheet>
  );
}

function ReminderForm({ day, onDone }: { day?: Date; onDone: () => void }) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);
  // Pre-filled with the selected day at 09:00 so a reminder lands where the user is looking.
  const form = useForm<ReminderInput>({
    resolver: zodResolver(reminderSchema),
    defaultValues: {
      title: "",
      date: day ? `${format(day, "yyyy-MM-dd")}T09:00` : "",
      description: "",
    },
  });

  function onSubmit(values: ReminderInput) {
    setError(null);
    startTransition(async () => {
      const res = await createReminder({
        title: values.title.trim(),
        date: toBackendDatetime(values.date),
        description: values.description.trim() || null,
      });
      if (res.ok) onDone();
      else setError(res.error);
    });
  }

  return (
    <>
      <SheetHeader>
        <SheetTitle>Nouveau rappel</SheetTitle>
        <SheetDescription>Visible uniquement par vous.</SheetDescription>
      </SheetHeader>
      <Form {...form}>
        <form
          onSubmit={form.handleSubmit(onSubmit)}
          className="flex flex-col gap-4 px-4 pb-4"
        >
          <FormField
            control={form.control}
            name="title"
            render={({ field }) => (
              <FormItem>
                <FormLabel className="text-xs font-medium text-muted-foreground">
                  Titre
                </FormLabel>
                <FormControl>
                  <Input {...field} />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="date"
            render={({ field }) => (
              <FormItem>
                <FormLabel className="text-xs font-medium text-muted-foreground">
                  Date
                </FormLabel>
                <FormControl>
                  <DateTimeInput
                    value={field.value}
                    onChange={field.onChange}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="description"
            render={({ field }) => (
              <FormItem>
                <FormLabel className="text-xs font-medium text-muted-foreground">
                  Description
                </FormLabel>
                <FormControl>
                  <Textarea rows={3} {...field} />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <Button type="submit" disabled={pending}>
            {pending ? "Enregistrement…" : "Créer le rappel"}
          </Button>
        </form>
      </Form>
    </>
  );
}
