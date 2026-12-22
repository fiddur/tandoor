import {computed, ref} from "vue";
import {useStorage} from "@vueuse/core";

/** not part of the DOM typings, only chromium based browsers have it */
interface BeforeInstallPromptEvent extends Event {
    prompt: () => Promise<unknown>
}

const offer = ref<BeforeInstallPromptEvent | null>(null)
// same key as the public site (cookbook/templates/public/_install.html), dismissing it once is enough
const dismissed = useStorage('INSTALL_APP_DISMISSED', false)

const isInstalled = window.matchMedia('(display-mode: standalone)').matches || (navigator as any).standalone === true
const canOffer = 'onbeforeinstallprompt' in window
const isTouchDevice = window.matchMedia('(pointer: coarse)').matches

/**
 * Listen for the browser's install offer. It is only made once per page load, possibly before
 * any component is mounted, so this must be called when the app starts.
 */
export function watchInstallOffer() {
    if (isInstalled) {
        return
    }
    window.addEventListener('beforeinstallprompt', (event) => {
        event.preventDefault()
        offer.value = event as BeforeInstallPromptEvent
    })
    window.addEventListener('appinstalled', () => {
        offer.value = null
    })
}

/**
 * state of the nudge to install the site as an app
 */
export function useInstallApp() {
    /** the browser can open its install dialog */
    const showButton = computed(() => !dismissed.value && offer.value != null)
    /** browsers without an install dialog (iPhone, iPad, Firefox on Android) need instructions instead */
    const showInstructions = computed(() => !dismissed.value && !isInstalled && !canOffer && isTouchDevice)

    function install() {
        // an offer can only be used once
        offer.value?.prompt()
        offer.value = null
    }

    function dismiss() {
        dismissed.value = true
    }

    return {showButton, showInstructions, install, dismiss}
}
