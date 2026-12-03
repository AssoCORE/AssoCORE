/* eslint-disable @next/next/no-img-element */
import type { ComponentProps } from "react";

/**
 * A plain <img> for user content: uploads of unknown size, local previews of
 * picked files, images the BFF streams after an access check. next/image would
 * need every source declared and would cache what the BFF access-checks.
 */
export function UserImage({
  alt,
  ...props
}: ComponentProps<"img"> & { alt: string }) {
  // biome-ignore lint/performance/noImgElement: see above
  return <img alt={alt} {...props} />;
}
