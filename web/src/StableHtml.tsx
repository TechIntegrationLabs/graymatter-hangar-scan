import { Html } from "@react-three/drei";
import { useThree } from "@react-three/fiber";
import { useState, type ComponentProps } from "react";

/**
 * drei <Html> with its DOM target fixed at mount.
 *
 * drei picks its target as `events.connected || gl.domElement.parentNode` on every render. When a Canvas unmounts,
 * r3f calls events.disconnect(), which clears `connected` and re-renders every label with a different target just
 * before deletion. drei then unmounts its React root (deferred, because React is mid-commit) and creates a second
 * root on the same element; that root clears the element, and the deferred unmount later fails with
 * "removeChild: the node to be removed is not a child of this node". Pinning the target once removes the switch.
 */
export function StableHtml(props: ComponentProps<typeof Html>) {
  const { events, gl } = useThree();
  const [portal] = useState(() => ({
    current: ((events.connected as HTMLElement | undefined) || (gl.domElement.parentNode as HTMLElement)),
  }));
  return <Html portal={portal} {...props} />;
}
