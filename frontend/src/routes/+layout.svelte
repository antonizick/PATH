<script lang="ts">
  import '../app.css';
  import 'katex/dist/katex.min.css';
  // Self-hosted (no CDN call — fits PATH's local-first architecture). Loading
  // the real font matters for --mono specifically: box-drawing glyphs render
  // at inconsistent widths in most fallback monospace fonts, which shears
  // ASCII diagrams even though the CSS already names a monospace stack.
  import '@fontsource/jetbrains-mono/400.css';
  import '@fontsource/jetbrains-mono/600.css';
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { user, loadUser, logout, watchAuthChanges, PUBLIC_ROUTES } from '$lib/stores';
  import { setPrefs, watchSystemTheme, prefs } from '$lib/theme';
  import ThemeToggle from '$lib/components/ThemeToggle.svelte';
  import Banner from '$lib/components/Banner.svelte';
  import NewUserPopup from '$lib/components/NewUserPopup.svelte';
  import SetupBanner from '$lib/components/SetupBanner.svelte';
  import Sidebar from '$lib/components/Sidebar.svelte';

  let { children } = $props();
  let ready = $state(false);


  onMount(async () => {
    watchAuthChanges();
    watchSystemTheme();
    setPrefs($prefs);
    const u = await loadUser();
    // The saved choice follows the account; a user who has not chosen keeps this browser's.
    if (u?.ui_prefs && Object.keys(u.ui_prefs).length) setPrefs(u.ui_prefs);
    const path = $page.url.pathname;
    if (!u && !PUBLIC_ROUTES.includes(path)) {
      await goto('/login');
    }
    ready = true;
  });

  const nav = [
    { href: '/', label: 'Home' },
    { href: '/dashboard', label: 'Dashboard' },
    { href: '/designer', label: 'Curriculum' },
    { href: '/sources', label: 'Sources' },
    { href: '/learn', label: 'Learn' },
    { href: '/tests', label: 'Tests' },
    { href: '/review', label: 'Review' },
    { href: '/professor', label: 'Tutor' }
  ];
</script>

<a class="skip-link" href="#main">Skip to main content</a>
<div class="shell">
  {#if $user}
    <Banner />
    {#if $user.role === 'admin'}<SetupBanner />{/if}
    <NewUserPopup />
  {/if}

  <div class="layout-wrapper">
    {#if $user}
      <Sidebar />
    {/if}

    <div class="main-content">
      {#if $user}
        <header class="topbar">
          <div class="brand">
            <img class="logo" src="/path-logo.jpg" alt="PATH logo" />
            <span class="wordmark">PATH</span>
            <span class="tagline muted">Personalized Adaptive Training Hub</span>
          </div>
          <nav class="links" aria-label="Main">
            {#each nav as item}
              <a class="navlink" class:active={$page.url.pathname === item.href} aria-current={$page.url.pathname === item.href ? 'page' : undefined} href={item.href}>{item.label}</a>
            {/each}
          </nav>
          <div class="account">
            {#if $user.role === 'admin'}<a class="navlink" href="/admin">Admin</a>{/if}
            <ThemeToggle compact />
            <span class="muted">{$user.display_name}</span>
            <button class="btn nowrap" onclick={logout}>Sign out</button>
          </div>
        </header>
      {/if}

      <main class="content" id="main" tabindex="-1">
        {#if ready}
          {@render children()}
        {:else}
          <p class="muted">Loading…</p>
        {/if}
      </main>
    </div>
  </div>
</div>

<style>
  .shell {
    min-height: 100vh;
    display: flex;
    flex-direction: column;
  }

  .layout-wrapper {
    display: flex;
    flex: 1;
  }

  .main-content {
    display: flex;
    flex-direction: column;
    flex: 1;
  }

  .topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1.5rem;
    padding: 0.7rem 1.5rem;
    border-bottom: 1px solid var(--border);
    background: var(--bg-raised);
    position: sticky;
    top: 0;
    z-index: 10;
  }

  .brand { display: flex; align-items: center; gap: 0.6rem; }

  .logo {
    width: 32px; height: 32px;
    object-fit: cover;
    border: 1px solid var(--accent-dim);
    border-radius: 8px;
    box-shadow: 0 0 14px var(--accent-glow);
  }

  .wordmark { font-family: var(--serif); font-size: 1.2rem; color: var(--text-bright); letter-spacing: 1px; }
  .tagline { font-size: 0.78rem; }

  .links { display: flex; gap: 0.4rem; margin-left: auto; }

  .navlink {
    color: var(--text-dim);
    padding: 0.4rem 0.7rem;
    border-radius: 7px;
    font-size: 0.9rem;
  }

  .navlink:hover { color: var(--text-bright); text-decoration: none; background: var(--bg-card); }
  .navlink.active { color: var(--accent); font-weight: 600; background: var(--bg-card); }

  .nowrap { white-space: nowrap; }
  .account { display: flex; align-items: center; gap: 0.8rem; }

  .content { max-width: 980px; margin: 0 auto; padding: 2rem 1.5rem 4rem; width: 100%; }

  @media (max-width: 720px) {
    .tagline { display: none; }
    .links { margin-left: 0; flex-wrap: wrap; }
  }
</style>
