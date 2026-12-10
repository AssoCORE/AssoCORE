"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { addHours, format } from "date-fns";
import { ImagePlus, X } from "lucide-react";
import { useRef, useState, useTransition } from "react";
import { useForm } from "react-hook-form";

import { DateTimeInput } from "@/components/custom/date-time-input";
import { eurosToCents } from "@/components/custom/expense-sheet";
import { UserImage } from "@/components/custom/user-image";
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
import {
  createEvent,
  type EventInput,
  removeEventPhoto,
  setEventPhoto,
  updateEvent,
} from "@/lib/actions";
import { setEventPrice } from "@/lib/actions/payments";
import { EVENT_PHOTO_MAX_BYTES, eventPhotoUrl } from "@/lib/events";
import { fitImage } from "@/lib/images";
import {
  type EventFormInput,
  eventSchema,
  toBackendDatetime,
  toLocalInput,
} from "@/lib/schemas";
import type { EventOut } from "@/lib/types";

const INPUT_FORMAT = "yyyy-MM-dd'T'HH:mm";

/** `day` pre-fills a new event from the calendar (#70): 18:00 to 19:00 that day. */
function defaultsOf(event?: EventOut, day?: Date): EventFormInput {
  const at = (h: number) => (day ? `${format(day, "yyyy-MM-dd")}T${h}:00` : "");
  return {
    title: event?.title ?? "",
    description: event?.description ?? "",
    start_date: event ? toLocalInput(event.start_date) : at(18),
    end_date: event ? toLocalInput(event.end_date) : at(19),
    registrations_limits:
      event?.registrations_limits != null
        ? String(event.registrations_limits)
        : "",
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
  // A picked photo, sent after the event is saved; or the current one removed.
  const fileInput = useRef<HTMLInputElement>(null);
  const [photoFile, setPhotoFile] = useState<File | null>(null);
  const [photoRemoved, setPhotoRemoved] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const photo = photoFile
    ? URL.createObjectURL(photoFile)
    : event?.photo_version && !photoRemoved
      ? eventPhotoUrl(event)
      : null;

  /** The end follows the start until it is after it: one hour later. */
  function onStartChange(value: string, set: (v: string) => void) {
    set(value);
    const end = form.getValues("end_date");
    if (value && (!end || end <= value))
      form.setValue(
        "end_date",
        format(addHours(new Date(value), 1), INPUT_FORMAT),
        { shouldValidate: form.formState.isSubmitted }
      );
  }

  function onSubmit(values: EventFormInput) {
    const body: EventInput = {
      title: values.title.trim(),
      description: values.description.trim() || null,
      start_date: toBackendDatetime(values.start_date),
      end_date: toBackendDatetime(values.end_date),
      registrations_limits: values.registrations_limits
        ? Number(values.registrations_limits)
        : null,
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
      if (photoFile) {
        const body = new FormData();
        body.append("file", photoFile);
        const up = await setEventPhoto(res.data.id, body);
        if (!up.ok)
          return setError(
            `Évènement enregistré, mais pas la photo : ${up.error}`
          );
      } else if (photoRemoved && event?.photo_version) {
        const removed = await removeEventPhoto(res.data.id);
        if (!removed.ok) return setError(removed.error);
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
                    onChange={(v) => onStartChange(v, field.onChange)}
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
                  Nombre de places (vide : sans limite)
                </FormLabel>
                <FormControl>
                  <Input
                    type="number"
                    min={1}
                    step={1}
                    inputMode="numeric"
                    placeholder="Sans limite"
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
          <div className="grid gap-2">
            <span className="text-xs font-medium text-muted-foreground">
              Photo
            </span>
            <div className="flex items-center gap-3">
              {photo && (
                <div className="relative">
                  <UserImage
                    src={photo}
                    alt=""
                    className="h-20 w-32 rounded-md border object-cover"
                  />
                  <button
                    type="button"
                    aria-label="Retirer la photo"
                    className="absolute -top-2 -right-2 rounded-full bg-background p-0.5 shadow"
                    onClick={() => {
                      setPhotoFile(null);
                      setPhotoRemoved(true);
                    }}
                  >
                    <X className="size-3.5" />
                  </button>
                </div>
              )}
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => fileInput.current?.click()}
              >
                <ImagePlus /> {photo ? "Changer" : "Ajouter"}
              </Button>
              <input
                ref={fileInput}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                hidden
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  if (!f) return;
                  setNotice(null);
                  // A larger photo is compressed in the browser rather than refused.
                  void fitImage(f, EVENT_PHOTO_MAX_BYTES).then((fitted) => {
                    if (!fitted) return setNotice("Image illisible.");
                    setPhotoFile(fitted.file);
                    setNotice(fitted.note);
                  });
                }}
              />
            </div>
            <p className="text-xs text-muted-foreground">
              {notice ??
                "Si des personnes sont reconnaissables, demandez-leur leur accord."}
            </p>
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
