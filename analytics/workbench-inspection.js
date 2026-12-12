// Workbench renders chart tiles after navigation and can recreate them on layout changes.
(() => {
  const inspectionUrl = document.currentScript.dataset.inspectionUrl;
  let link;

  function attachLink() {
    if (link?.isConnected) return;
    const header = document.querySelector('[data-tile-id="holiday-outdoor-humidity"] section > header');
    if (!header) return;

    const row = document.createElement('div');
    row.style.cssText = 'padding:4px 12px; font:14px/1.5 system-ui;';
    link = document.createElement('a');
    link.href = inspectionUrl;
    link.textContent = 'Open A3 inspection';
    link.style.cssText = 'color:#006b72; text-decoration:underline; font-weight:600;';
    row.append(link, document.createTextNode(' · Read only'));
    header.after(row);
  }

  attachLink();
  new MutationObserver(attachLink).observe(document.body, {childList:true, subtree:true});
})();
