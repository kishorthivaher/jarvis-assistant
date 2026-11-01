/* JARVIS background reminder notifications. Served at the site root. */
self.addEventListener('push', event => {
  let payload = {};
  try { payload = event.data ? event.data.json() : {}; } catch (_) {}
  const title = payload.title || 'JARVIS Reminder';
  const options = {
    body: payload.body || 'You have a reminder.',
    tag: payload.tag || 'jarvis-reminder',
    icon: '/static/images/jarvis-icon.png',
    badge: '/static/images/jarvis-icon.png',
    data: {url: payload.url || '/'},
    renotify: true
  };
  event.waitUntil((async () => {
    const clients = await self.clients.matchAll({type: 'window', includeUncontrolled: true});
    const visible = clients.find(client => client.visibilityState === 'visible');
    if (visible) {
      visible.postMessage({type: 'JARVIS_REMINDER', payload: {title, body: options.body}});
      return;
    }
    await self.registration.showNotification(title, options);
  })());
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  const target = new URL(
    event.notification.data && event.notification.data.url || '/',
    self.location.origin
  ).href;
  event.waitUntil((async () => {
    const clients = await self.clients.matchAll({type: 'window', includeUncontrolled: true});
    for (const client of clients) {
      if (client.url.startsWith(self.location.origin) && 'focus' in client) {
        await client.focus();
        return;
      }
    }
    if (self.clients.openWindow) await self.clients.openWindow(target);
  })());
});
