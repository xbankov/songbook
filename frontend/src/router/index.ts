import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { getServerUrl, isNativeApp } from '../api/server'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'Login',
    component: () => import('../views/LoginView.vue'),
  },
  {
    path: '/server',
    name: 'Server',
    component: () => import('../views/ServerView.vue'),
  },
  {
    path: '/',
    redirect: '/songs',
  },
  {
    path: '/songs',
    name: 'Songs',
    component: () => import('../views/SongsView.vue'),
  },
  {
    path: '/songs/new',
    name: 'SongNew',
    component: () => import('../views/SongEditView.vue'),
  },
  {
    path: '/songs/:id/print',
    name: 'SongPrint',
    component: () => import('../views/SongPrintView.vue'),
  },
  {
    // Old play-mode links and bookmarks land on the song page in performance
    // mode (#140).
    path: '/songs/:id/play',
    redirect: (to) => ({
      name: 'SongDetail',
      params: { id: to.params.id },
      query: { ...to.query, performance: '1' },
    }),
  },
  {
    path: '/songs/:id',
    name: 'SongDetail',
    component: () => import('../views/SongDetailView.vue'),
  },
  {
    path: '/songs/:id/edit',
    name: 'SongEdit',
    component: () => import('../views/SongEditView.vue'),
  },
  {
    path: '/songbooks',
    name: 'Songbooks',
    component: () => import('../views/SongbooksView.vue'),
  },
  {
    path: '/songbooks/:id',
    name: 'SongbookDetail',
    component: () => import('../views/SongbookDetailView.vue'),
  },
  {
    path: '/discover',
    name: 'Discover',
    component: () => import('../views/DiscoverView.vue'),
  },
  {
    path: '/tools',
    name: 'Tools',
    component: () => import('../views/ToolsView.vue'),
  },
  {
    path: '/tools/tab-player',
    name: 'TabPlayer',
    component: () => import('../views/TabPlayerView.vue'),
  },
  {
    path: '/settings',
    name: 'Settings',
    component: () => import('../views/SettingsView.vue'),
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach((to, _from) => {
  // The Android app cannot do anything until it knows which server to use.
  if (isNativeApp() && !getServerUrl()) {
    return to.name === 'Server' ? undefined : { name: 'Server' }
  }
  const auth = useAuthStore()
  if (to.name !== 'Login' && to.name !== 'Server' && !auth.isAuthenticated) {
    return { name: 'Login' }
  }
})

export default router
