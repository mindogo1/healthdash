const address = location.href.split('#')[0].replace(/\/pair$/, ''), code = location.hash.slice(1);
document.getElementById('address').textContent = address;
document.getElementById('code').textContent = code;
document.getElementById('open').href = `healthdash://pair?url=${encodeURIComponent(address)}&code=${encodeURIComponent(code)}`;
document.body.style.cssText = 'font: 18px/1.5 system-ui, sans-serif; margin: 32px 24px; color-scheme: light dark';
document.getElementById('open').style.cssText = 'display: inline-block; padding: 14px 20px; border-radius: 12px; background: #0b7257; color: #fff; text-decoration: none; font-weight: 600';
