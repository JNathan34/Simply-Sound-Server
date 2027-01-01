<template>
  <component :is="prompt ? UiModal : 'div'" v-if="!prompt || open"
    v-bind="prompt ? {open, title:'Add your email'} : {class:'px-5 py-4'}" @close="dismiss">
    <form v-if="saved" class="grid gap-4" @submit.prevent="submit">
      <p class="text-sm text-muted">{{ prompt ? 'Use your email to sign in and recover your password. Only you can see it on your profile.' : 'Your name and username appear on your profile. Your email and date of birth stay private.' }}</p>
      <div v-if="!prompt" class="grid gap-3 sm:grid-cols-2">
        <UiInput v-model="fields.name" label="Display name" autocomplete="nickname" />
        <UiInput v-model.username="fields.username" label="Username" autocomplete="username" />
        <UiInput v-model="fields.birthday" label="Date of birth (optional)" type="date" autocomplete="bday" />
      </div>
      <UiInput v-model="fields.email" type="email" label="Email address" autocomplete="email" />
      <UiInput v-if="emailChanged || prompt" v-model="password" type="password" label="Current password" autocomplete="current-password" />
      <p v-if="error" role="alert" class="text-sm text-danger">{{ error }}</p>
      <div class="flex justify-end gap-2">
        <UiButton v-if="prompt" type="button" variant="ghost" :disabled="busy" @click="dismiss">Later</UiButton>
        <UiButton type="submit" :loading="busy" :disabled="!valid">{{prompt ? 'Add email' : 'Save details'}}</UiButton>
      </div>
    </form>
    <UiButton v-else-if="error" @click="load">Retry loading account</UiButton>
    <p v-else class="text-sm text-muted">Loading account…</p>
  </component>
</template>
<script setup>
import {computed, onMounted, ref} from 'vue'
import UiButton from '../ui/UiButton.vue'
import UiInput from '../ui/UiInput.vue'
import UiModal from '../ui/UiModal.vue'
import API from '/src/model/api'
import {useAuth} from '/src/model/auth'
import {useUi} from '/src/model/ui'

const props = defineProps({prompt: Boolean})
const auth = useAuth()
const ui = useUi()
const saved = ref(null)
const fields = ref({})
const open = ref(false)
const busy = ref(false)
const error = ref('')
const password = ref('')
const emailChanged = computed(()=>fields.value.email.trim().toLowerCase() !== saved.value.email)
const changes = computed(()=>{
  const patch = {}
  for (const key of ['name','username','birthday']) {
    const value = fields.value[key].trim()
    if (value !== saved.value[key]) patch[key] = value
  }
  if (emailChanged.value) {
    patch.email = fields.value.email.trim()
    patch.password = password.value
  }
  return patch
})
const valid = computed(()=>!busy.value && Object.keys(changes.value).length && (!emailChanged.value || (fields.value.email.trim() && password.value)))
function dismiss(){
  if(busy.value)return
  password.value=''
  open.value=false
}
function fill(data){
  saved.value=data
  fields.value={...data}
}
async function load(){
  error.value=''
  try {
    const {data}=await API.accountDetails()
    fill(data)
    open.value=props.prompt && data.email === ''
  }catch{error.value='Unable to load your account.'}
}
async function submit(){
  if(!valid.value)return
  busy.value=true
  error.value=''
  try {
    const {data}=await API.saveAccountDetails(changes.value)
    fill(data)
    auth.setUser({...auth.user.value,username:data.username})
    open.value=false
    ui.toast('Account saved',{kind:'success'})
  }catch(e){error.value=e.response?.data?.detail || 'Could not save changes. Try again.'}
  finally{password.value='';busy.value=false}
}
onMounted(load)
</script>
