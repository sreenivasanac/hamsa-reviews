import { Dialog as DialogPrimitive } from "@base-ui/react/dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./button";

export const DialogTitle = DialogPrimitive.Title;

export function DialogClose({ label = "Close" }: { label?: string }) {
  return <DialogPrimitive.Close render={<Button variant="icon" aria-label={label} />}><X size={20} aria-hidden /></DialogPrimitive.Close>;
}

/** A layer over the page: `drawer` slides in from the right (a bottom sheet on phones), `msheet` from the bottom, `light` fills the screen. */
export function Dialog({ kind, open, onClose, children, onKeyDown }: {
  kind: "drawer" | "msheet" | "light"; open: boolean; onClose: () => void; children: ReactNode; onKeyDown?: (e: React.KeyboardEvent) => void;
}) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Backdrop className="veil" />
        <DialogPrimitive.Popup className={kind} onKeyDown={onKeyDown}>{children}</DialogPrimitive.Popup>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
