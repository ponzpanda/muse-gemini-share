async function startSelection(tab) {
  if (!tab?.id) return;

  try {
    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      files: ["content.js"],
    });
    await chrome.tabs.sendMessage(tab.id, { type: "region-screenshot:start" });
    await chrome.action.setBadgeText({ tabId: tab.id, text: "" });
  } catch (error) {
    // brave://, chrome://, extension pages and some store pages cannot be injected.
    console.warn("範囲スクショを開始できませんでした:", error);
    try {
      await chrome.action.setBadgeBackgroundColor({ tabId: tab.id, color: "#c62828" });
      await chrome.action.setBadgeText({ tabId: tab.id, text: "!" });
      setTimeout(() => {
        chrome.action.setBadgeText({ tabId: tab.id, text: "" }).catch(() => {});
      }, 2500);
    } catch {
      // The tab may already be gone.
    }
  }
}

chrome.action.onClicked.addListener((tab) => {
  void startSelection(tab);
});

const MENU_ID = "region-screenshot-start";

function ensureContextMenu() {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: MENU_ID,
      title: "範囲スクショを開始",
      contexts: ["page", "selection", "link", "image", "video", "audio", "frame"],
    });
  });
}

chrome.runtime.onInstalled.addListener(ensureContextMenu);
chrome.runtime.onStartup.addListener(ensureContextMenu);
// Also run on service-worker wake so an unpacked reload picks the menu up
// even if onInstalled does not fire.
ensureContextMenu();

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId !== MENU_ID) return;
  void startSelection(tab);
});

chrome.commands.onCommand.addListener(async (command) => {
  if (command !== "start-selection") return;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  await startSelection(tab);
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.type !== "region-screenshot:capture") return false;

  const windowId = sender.tab?.windowId;
  chrome.tabs.captureVisibleTab(windowId, { format: "png" }, (dataUrl) => {
    const error = chrome.runtime.lastError;
    if (error || !dataUrl) {
      sendResponse({ ok: false, error: error?.message || "撮影に失敗しました" });
      return;
    }
    sendResponse({ ok: true, dataUrl });
  });

  return true; // Keep the message channel open for the async response.
});
