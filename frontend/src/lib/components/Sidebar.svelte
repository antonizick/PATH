<script lang="ts">
  import { page } from '$app/stores';

  let isCollapsed = $state(true);

  const menuItems = [
    { href: '/', label: 'Home', icon: '🏠' },
    { href: '/dashboard', label: 'Dashboard', icon: '📊' },
    { href: '/designer', label: 'Create Curriculum', icon: '📚' },
    { href: '/learn', label: 'Learn / Study', icon: '✏️' },
    { href: '/tests', label: 'Take Test', icon: '✓' },
  ];

  const accountItem = { href: '/settings', label: 'Account', icon: '⚙' };
</script>

<aside class="sidebar" class:collapsed={isCollapsed}>
  <div class="toggle-btn">
    <button
      title={isCollapsed ? 'Expand menu' : 'Collapse menu'}
      onclick={() => isCollapsed = !isCollapsed}
    >
      {isCollapsed ? '→' : '←'}
    </button>
  </div>

  <nav class="menu">
    {#each menuItems as item}
      <a
        href={item.href}
        class="menu-item"
        class:active={$page.url.pathname === item.href}
        title={isCollapsed ? item.label : ''}
      >
        <span class="icon">{item.icon}</span>
        {#if !isCollapsed}
          <span class="label">{item.label}</span>
        {/if}
      </a>
    {/each}
  </nav>

  <div class="menu-spacer"></div>

  <nav class="menu menu-bottom">
    <a
      href={accountItem.href}
      class="menu-item"
      class:active={$page.url.pathname === accountItem.href}
      title={isCollapsed ? accountItem.label : ''}
    >
      <span class="icon">{accountItem.icon}</span>
      {#if !isCollapsed}
        <span class="label">{accountItem.label}</span>
      {/if}
    </a>
  </nav>
</aside>

<style>
  .sidebar {
    display: flex;
    flex-direction: column;
    width: 240px;
    background: var(--bg-raised);
    border-right: 1px solid var(--border);
    padding: 1rem 0.75rem;
    gap: 0.5rem;
    transition: width 0.3s ease;
    overflow-y: auto;
    overflow-x: hidden;
  }

  .sidebar.collapsed {
    width: 64px;
  }

  .toggle-btn {
    display: flex;
    justify-content: center;
    margin-bottom: 0.5rem;
  }

  .toggle-btn button {
    padding: 0.5rem;
    border: none;
    background: transparent;
    color: var(--text-dim);
    cursor: pointer;
    border-radius: 6px;
    font-size: 1rem;
    transition: color 0.15s, background 0.15s;
  }

  .toggle-btn button:hover {
    color: var(--text-bright);
    background: var(--bg-card);
  }

  .menu {
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
  }

  .menu-spacer {
    flex: 1;
  }

  .menu-bottom {
    border-top: 1px solid var(--border);
    padding-top: 0.75rem;
  }

  .menu-item {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: 0.6rem 0.75rem;
    border-radius: 7px;
    color: var(--text-dim);
    text-decoration: none;
    transition: color 0.15s, background 0.15s;
    white-space: nowrap;
  }

  .menu-item:hover {
    color: var(--text-bright);
    background: var(--bg-card);
  }

  .menu-item.active {
    color: var(--accent);
    background: var(--bg-card);
  }

  .icon {
    font-size: 1.1rem;
    flex-shrink: 0;
  }

  .label {
    font-size: 0.9rem;
    font-weight: 500;
  }

  @media (max-width: 768px) {
    .sidebar {
      display: none;
    }
  }
</style>
