"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { format } from "date-fns";
import { useState, useTransition } from "react";
import { useForm } from "react-hook-form";

import { DateTimeInput } from "@/components/custom/date-time-input";
import { eurosToCents } from "@/components/custom/expense-sheet";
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
import { Label } from "@/components/ui/label";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { createEvent, type EventInput, updateEvent } from "@/lib/actions";
import { setEventPrice } from "@/lib/actions/payments";
import {
  type EventFormInput,
  eventSchema,
  toBackendDatetime,
  toLocalInput,
} from "@/lib/schemas";
import type { EventOut } from "@/lib/types";

/** `day` pre-fills a new event from the calendar (#70): 18:00 to 20:00 that day. */
function defaultsOf(event?: EventOut, day?: Date): EventFormInput {
  const at = (h: number) => (day ? `${format(day, "yyyy-MM-dd")}T${h}:00` : "");
  return {
    title: event?.title ?? "",
    description: event?.description ?? "",
    start_date: event ? toLocalInput(event.start_date) : at(18),
    end_date: event ? toLocalInput(event.end_date) : at(20),
    registrations_limits: event ? String(event.registrations_limits) : "",
  };
}

/** Create an event (no `event`) or edit one. Staff/admin, or the creator, server-side. */
export function EventFormSheet({
  open,
  onOpenChange,
  event,
  defaultDay,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  event?: EventOut;
  /** New events only: the calendar day to start from. */
  defaultDay?: Date;
}) {
  // SheetContent unmounts when closed, so the form below starts fresh — from the
  // event as it is now — every time the sheet opens.
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="overflow-y-auto">
        <EventForm
          event={event}
          defaultDay={defaultDay}
          onDone={() => onOpenChange(false)}
        />
      </SheetContent>
    </Sheet>
  );
}

function EventForm({
  event,
  defaultDay,
  onDone,
}: {
  event?: EventOut;
  defaultDay?: Date;
  onDone: () => void;
}) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);
  // Ticket price (#303): set on its own route, `PUT/DELETE /event/{id}/price`.
  // Empty means free.
  const initialPrice = event?.price_cents ?? null;
  const [price, setPrice] = useState(
    initialPrice ? (initialPrice / 100).toFixed(2).replace(".", ",") : ""
  );
  const form = useForm<EventFormInput>({
    resolver: zodResolver(eventSchema),
    defaultValues: defaultsOf(event, defaultDay),
  });

  function onSubmit(values: EventFormInput) {
    const body: EventInput = {
      title: values.title.trim(),
      description: values.description.trim() || null,
      start_date: toBackendDatetime(values.start_date),
      end_date: toBackendDatetime(values.end_date),
      registrations_limits: Number(values.registrations_limits),
    };
    const priceCents = price.trim() ? eurosToCents(price) : null;
    if (price.trim() && (priceCents === null || priceCents < 100)) {
      setError("Prix invalide (1 € minimum, vide si gratuit).");
      return;
    }
    setError(null);
    startTransition(async () => {
      const res = event
        ? await updateEvent(event.id, body)
        : await createEvent(body);
      if (!res.ok) return setError(res.error);
      if (priceCents !== initialPrice) {
        const priced = await setEventPrice(res.data.id, priceCents);
        if (!priced.ok) return setError(priced.error);
      }
      onDone();
    });
  }

  return (
    <>
      <SheetHeader>
        <SheetTitle>
          {event ? "Modifier l'évènement" : "Nouvel évènement"}
        </SheetTitle>
        <SheetDescription>
          {event
            ? "Les inscrits seront notifiés de la modification."
            : "L'évènement sera visible par tous les adhérents."}
        </SheetDescription>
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
            name="description"
            render={({ field }) => (
              <FormItem>
                <FormLabel className="text-xs font-medium text-muted-foreground">
                  Description
                </FormLabel>
                <FormControl>
                  <Textarea rows={4} {...field} />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="start_date"
            render={({ field }) => (
              <FormItem>
                <FormLabel className="text-xs font-medium text-muted-foreground">
                  Début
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
            name="end_date"
            render={({ field }) => (
              <FormItem>
                <FormLabel className="text-xs font-medium text-muted-foreground">
                  Fin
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
            name="registrations_limits"
            render={({ field }) => (
              <FormItem>
                <FormLabel className="text-xs font-medium text-muted-foreground">
                  Nombre de places
                </FormLabel>
                <FormControl>
                  <Input
                    type="number"
                    min={1}
                    step={1}
                    inputMode="numeric"
                    {...field}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <div className="grid gap-2">
            <Label
              htmlFor="event-price"
              className="flex flex-wrap items-center gap-2 text-xs font-medium text-muted-foreground"
            >
              Prix du billet (€, vide si gratuit)
            </Label>
            <Input
              id="event-price"
              inputMode="decimal"
              placeholder="Gratuit"
              value={price}
              onChange={(e) => setPrice(e.target.value)}
            />
          </div>
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <Button type="submit" disabled={pending}>
            {pending
              ? "Enregistrement…"
              : event
                ? "Enregistrer"
                : "Créer l'évènement"}
          </Button>
        </form>
      </Form>
    </>
  );
}
