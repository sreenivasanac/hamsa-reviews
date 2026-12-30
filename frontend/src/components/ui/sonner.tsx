import { Check, TriangleAlert } from "lucide-react";
import { Toaster as Sonner } from "sonner";

export const Toaster = () => (
  <Sonner position="bottom-center" theme="light" toastOptions={{ unstyled: true, classNames: { toast: "toast-placard" } }}
    icons={{ success: <Check size={20} aria-hidden />, error: <TriangleAlert size={20} aria-hidden /> }} />
);
