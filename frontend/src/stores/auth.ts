import { defineStore } from 'pinia'
import { nextTick } from 'vue'
import { apiPost } from '../api/client'
import { librarySync } from '../localStore/librarySync'

interface AuthState {
  accessToken: string | null
}

export const useAuthStore = defineStore('auth', {
  state: (): AuthState => ({
    accessToken: null,
  }),
  getters: {
    isAuthenticated: (state) => !!state.accessToken,
  },
  actions: {
    async login(username: string, password: string) {
      const result = await apiPost<{ access_token: string; token_type: string }>(
        '/api/auth/login',
        { username, password },
      )
      this.accessToken = result.access_token
    },
    async logout() {
      // Started before the token goes, so a running download stops before
      // it asks for a page without a login (that 401 would leave the page).
      // The songs stay on a shared device otherwise.
      const cleared = librarySync.clear()
      this.accessToken = null
      // The persisted-state plugin writes {"accessToken":null}; remove the key
      // after that write so no auth state is left behind.
      await nextTick()
      localStorage.removeItem('auth')
      await cleared
    },
  },
  persist: true,
})
