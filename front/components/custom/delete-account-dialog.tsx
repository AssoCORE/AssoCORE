"use client";

import { Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { deleteMe } from "@/lib/actions";

// What erasure does (art. 17), per the P4 spec (#197). Keep it in step with
// `DELETE /user/me` as later features add data: F13 adds open loans, for one.
const erased = [
  "Votre profil : nom, prénom, email, téléphone, date de naissance",
  "Vos rôles, notifications et rappels",
  "Vos inscriptions et présences aux évènements",
  "Votre compte Nextcloud et tous vos fichiers",
];

const kept = [
  "Les évènements que vous avez créés restent, sans votre nom",
  "Les paiements, reçus et factures sont conservés 10 ans, détachés de votre compte (obligation légale, Code de commerce L123-22)",
];

export function DeleteAccountDialog({
  username,
  disabled,
}: {
  username: string;
  disabled?: boolean;
}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  function onDelete() {
    setError(null);
    startTransition(async () => {
      const res = await deleteMe();
      if (res.ok) {
        router.push("/login");
        router.refresh();
      } else {
        setError(res.error);
      }
    });
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        setOpen(v);
        setTyped("");
        setError(null);
      }}
    >
      <DialogTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          className="text-brand-red hover:text-brand-red"
          disabled={disabled}
        >
          <Trash2 />
          Supprimer mon compte
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Supprimer votre compte ?</DialogTitle>
          <DialogDescription>
            C’est définitif : rien ne pourra être récupéré. Pensez à télécharger
            vos données avant.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-4 text-sm">
          <div>
            <h3 className="mb-1 font-medium">Ce qui est effacé</h3>
            <ul className="list-disc space-y-0.5 pl-5 text-muted-foreground">
              {erased.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          </div>
          <div>
            <h3 className="mb-1 font-medium">Ce qui est conservé</h3>
            <ul className="list-disc space-y-0.5 pl-5 text-muted-foreground">
              {kept.map((k) => (
                <li key={k}>{k}</li>
              ))}
            </ul>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="confirm-username">
              Tapez <strong>{username}</strong> pour confirmer
            </Label>
            <Input
              id="confirm-username"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              autoComplete="off"
            />
          </div>
          {error && (
            <p role="alert" className="text-destructive">
              {error}
            </p>
          )}
        </div>

        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => setOpen(false)}
            disabled={pending}
          >
            Annuler
          </Button>
          <Button
            variant="destructive"
            onClick={onDelete}
            disabled={typed !== username || pending}
          >
            {pending ? "Suppression…" : "Supprimer définitivement"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
