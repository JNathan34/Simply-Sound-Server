<template>
  <div class="flex min-w-0 flex-col gap-8">
    <SettingGroup title="Simply Sound for Android" description="Install the app and sign in with your email address and password.">
      <div class="flex flex-wrap items-center gap-4 px-5 py-4">
        <img :src="'/simply-sound.svg?v=ss2'" alt="" width="52" height="52" />
        <div class="min-w-0 flex-1">
          <p class="text-xs font-medium text-muted">Server address</p>
          <p class="break-all text-sm font-semibold">{{ address }}</p>
        </div>
        <UiButton :href="ANDROID_REPO" icon="download">Get the app</UiButton>
      </div>
    </SettingGroup>

    <SettingGroup
      :title="t('apps.serverGroup')"
      :description="t('apps.serverGroupHint')"
    >
      <SettingRow
        :label="t('apps.serverName')"
        :description="t('apps.serverNameHint')"
        stacked
      >
        <form
          v-if="auth.isAdmin.value"
          class="flex w-full flex-col gap-2 sm:flex-row sm:items-end"
          @submit.prevent="saveName"
        >
          <UiInput
            v-model="serverName"
            class="min-w-0 flex-1"
            :label="t('apps.serverName')"
            icon="server"
            :error="nameError"
          />
          <UiButton
            type="submit"
            :loading="savingName"
            :disabled="!serverName.trim() || serverName.trim() === info?.name"
          >
            {{ t('apps.save') }}
          </UiButton>
        </form>
        <p v-else-if="info" class="text-sm font-semibold">{{ info.name }}</p>
        <UiSkeleton v-else-if="!infoLoaded" class="h-4 w-40" />
        <UiSkeleton v-if="!info && !infoLoaded" class="mt-1 h-3 w-56" />
        <p v-if="info" class="text-[12px] text-faint">
          {{ t('apps.serverId', { id: info.server_id }) }} · Simply Sound
          {{ info.version }}
        </p>
      </SettingRow>
    </SettingGroup>

    <!-- Subsonic apps: the /rest API and app passwords -->
    <SubsonicSettings @password-made="loadDevices" />

    <!-- ListenBrainz: one's own plays sent to one's own profile -->
    <ListenBrainzSettings />

    <!-- Aurral: Downtify as one of its download sources -->
    <AurralSettings v-if="auth.isAdmin.value" @key-made="loadDevices" />

    <!-- The Spotify companion: your own version of personal mixes -->
    <SpotifyCompanionSettings
      v-if="auth.isAdmin.value"
      @key-made="loadDevices"
    />

    <!-- Paired apps -->
    <SettingGroup
      :title="t('apps.devicesGroup')"
      :description="
        auth.isAdmin.value
          ? t('apps.devicesGroupAdminHint')
          : t('apps.devicesGroupHint')
      "
    >
      <div class="flex items-center justify-between gap-3 px-5 py-4">
        <UiSkeleton v-if="!devicesLoaded" class="h-4 w-28" />
        <p v-else class="text-sm text-muted">
          {{ t('apps.deviceCount', { count: devices.length }) }}
        </p>
      </div>
      <UiSkeletonRows
        v-if="!devicesLoaded"
        :count="2"
        cover="size-10"
        round
        action
        row-class="h-16 px-5"
        gap="gap-0"
      />
      <ul v-else-if="devices.length" class="flex animate-reveal flex-col">
        <li
          v-for="device in devices"
          :key="device.id"
          class="flex items-center gap-3 px-5 py-3"
        >
          <span
            class="flex size-10 shrink-0 items-center justify-center rounded-full bg-surface-2 text-muted"
          >
            <AppIcon name="monitor" :size="18" />
          </span>
          <span class="flex min-w-0 flex-1 flex-col">
            <span class="truncate text-sm font-semibold">{{
              device.name
            }}</span>
            <span class="truncate text-[12px] text-muted">
              {{ deviceDetails(device) }}
            </span>
          </span>
          <UiButton
            size="sm"
            variant="ghost"
            icon="trash"
            @click="revoke(device)"
          >
            {{ t('apps.revoke') }}
          </UiButton>
        </li>
      </ul>
    </SettingGroup>

    <!-- Signing out -->
    <SettingGroup
      v-if="!auth.authDisabled.value"
      :title="t('apps.signOutGroup')"
    >
      <SettingRow
        :label="t('apps.signOutEverywhere')"
        :description="t('apps.signOutEverywhereHint')"
      >
        <UiButton variant="danger" icon="lock" @click="signOutEverywhere">
          {{ t('apps.signOutEverywhereButton') }}
        </UiButton>
      </SettingRow>
    </SettingGroup>

  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import AppIcon from '../ui/AppIcon.vue'
import UiButton from '../ui/UiButton.vue'
import UiInput from '../ui/UiInput.vue'
import UiSkeleton from '../ui/UiSkeleton.vue'
import UiSkeletonRows from '../ui/UiSkeletonRows.vue'
import SettingGroup from './SettingGroup.vue'
import SettingRow from './SettingRow.vue'
import AurralSettings from './AurralSettings.vue'
import ListenBrainzSettings from './ListenBrainzSettings.vue'
import SubsonicSettings from './SubsonicSettings.vue'
import SpotifyCompanionSettings from './SpotifyCompanionSettings.vue'
import API from '/src/model/api'
import { useAuth } from '/src/model/auth'
import { useUi } from '/src/model/ui'
import { timeAgo } from '/src/lib/format'
import { useI18n } from '/src/i18n'

const { t, locale } = useI18n()
const ui = useUi()
const auth = useAuth()

const ANDROID_REPO = 'https://github.com/JNathan34/Simply-Sound/releases/latest'
const address = window.location.origin

const info = ref(null)
const serverName = ref('')
const nameError = ref('')
const savingName = ref(false)
const devices = ref([])
const devicesLoaded = ref(false)
const infoLoaded = ref(false)

function errorOf(err) {
  return err?.response?.data?.detail || t('toast.actionFailed')
}

async function loadInfo() {
  try {
    const res = await API.getServerInfo()
    info.value = res.data
    serverName.value = res.data.name
  } catch {
    // Shown as missing; the page stays usable.
  } finally {
    infoLoaded.value = true
  }
}

async function loadDevices() {
  try {
    const res = await API.listDevices()
    devices.value = res.data || []
  } catch {
    devices.value = []
  } finally {
    devicesLoaded.value = true
  }
}

async function saveName() {
  savingName.value = true
  nameError.value = ''
  try {
    const res = await API.renameServer(serverName.value.trim())
    info.value = res.data
    serverName.value = res.data.name
    ui.toast(t('apps.saved'), { kind: 'success' })
  } catch (err) {
    nameError.value = errorOf(err)
  } finally {
    savingName.value = false
  }
}

function deviceDetails(device) {
  const parts = []
  if (auth.isAdmin.value && device.username)
    parts.push(t('apps.ownedBy', { name: device.username }))
  if (device.platform) parts.push(device.platform)
  if (device.last_seen_at)
    parts.push(
      t('apps.lastSeen', { when: timeAgo(device.last_seen_at, locale.value) })
    )
  if (device.last_ip) parts.push(device.last_ip)
  return parts.join(' · ')
}

async function revoke(device) {
  const ok = await ui.confirm({
    title: t('apps.revokeTitle', { name: device.name }),
    body: t('apps.revokeBody'),
    confirmLabel: t('apps.revoke'),
    danger: true,
  })
  if (!ok) return
  try {
    await API.revokeDevice(device.id)
    devices.value = devices.value.filter((d) => d.id !== device.id)
  } catch (err) {
    ui.toast(errorOf(err), { kind: 'error' })
  }
}

let offMessage = null

async function signOutEverywhere() {
  const ok = await ui.confirm({
    title: t('apps.signOutEverywhereTitle'),
    body: t('apps.signOutEverywhereBody'),
    confirmLabel: t('apps.signOutEverywhereButton'),
    danger: true,
  })
  if (!ok) return
  try {
    await API.signOutEverywhere()
    window.location.reload()
  } catch (err) {
    ui.toast(errorOf(err), { kind: 'error' })
  }
}

onMounted(() => {
  loadInfo()
  loadDevices()
  offMessage = API.onMessage((data) => {
    if (data?.type === 'device_paired') loadDevices()
  })
})
onBeforeUnmount(() => offMessage?.())
</script>
