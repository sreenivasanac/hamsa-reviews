import { Button as ButtonPrimitive } from "@base-ui/react/button";
import { cn } from "@/lib/utils";

const VARIANTS = { default: "btn", main: "btn main", plain: "btn plain", icon: "icon-btn" };

/** One filled ("main") button per view, for its main action. */
export function Button({ className, variant = "default", ...props }: Omit<ButtonPrimitive.Props, "className"> & { className?: string; variant?: keyof typeof VARIANTS }) {
  return <ButtonPrimitive data-slot="button" className={cn(VARIANTS[variant], className)} {...props} />;
}
