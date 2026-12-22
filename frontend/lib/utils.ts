import { type ClassValue, clsx } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

const twMerge = extendTailwindMerge({ extend: { classGroups: { "font-size": ["text-2xs"] } } });

export const cn = (...inputs: ClassValue[]) => twMerge(clsx(inputs));
