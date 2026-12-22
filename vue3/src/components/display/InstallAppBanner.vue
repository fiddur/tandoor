<template>
    <v-alert v-if="showButton || showInstructions" class="mb-4 d-print-none" color="primary" variant="tonal" border="start" icon="fa-solid fa-mobile-screen">
        {{ $t('InstallAppHelp', {name: useUserPreferenceStore().activeSpace.name}) }}
        <template v-if="showInstructions">{{ $t('InstallAppManual') }}</template>
        <div class="mt-2">
            <v-btn v-if="showButton" class="me-2" color="primary" variant="flat" size="small" @click="install()">{{ $t('InstallApp') }}</v-btn>
            <v-btn variant="text" size="small" @click="dismiss()">{{ $t('NotNow') }}</v-btn>
        </div>
    </v-alert>
</template>

<script setup lang="ts">
import {useInstallApp} from "@/composables/useInstallApp.ts";
import {useUserPreferenceStore} from "@/stores/UserPreferenceStore";

const {showButton, showInstructions, install, dismiss} = useInstallApp()
</script>
