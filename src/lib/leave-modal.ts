import type { Href, useRouter } from 'expo-router';

/** Opens `href` from a screen presented as a modal (the record screen). A
 * replace keeps the old modal presentation under the new route, so the player
 * lands inside a modal and back or the swipe cannot leave it. Dismissing the
 * modal first and pushing on the screen underneath puts the player on the
 * ordinary stack, so back returns to the screen the modal was opened from. */
export function openFromModal(router: ReturnType<typeof useRouter>, href: Href) {
  if (router.canDismiss()) {
    router.dismiss();
    // Let the dismiss settle, or the push lands on the closing modal.
    setTimeout(() => router.push(href), 0);
    return;
  }
  router.replace(href);
}
