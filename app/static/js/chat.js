document.addEventListener("DOMContentLoaded", () => {
  const widget = document.querySelector("[data-chat-widget]");
  if (!widget) return;

  const messages = widget.querySelector("[data-chat-messages]");
  const form = widget.querySelector("[data-chat-form]");
  const input = widget.querySelector("[data-chat-input]");
  const sendButton = widget.querySelector("[data-chat-send]");
  const clearButton = widget.querySelector("[data-chat-clear]");
  const errorBox = widget.querySelector("[data-chat-error]");
  const disclosure = widget.querySelector("[data-chat-disclosure]");
  const privacyDisclosure = widget.querySelector("[data-chat-privacy]");
  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content;
  let sending = false;

  const showError = (message) => {
    errorBox.textContent = message;
    errorBox.hidden = false;
  };

  const clearError = () => {
    errorBox.textContent = "";
    errorBox.hidden = true;
  };

  const renderMessage = (message) => {
    const element = document.createElement("p");
    element.className = `chat-message chat-message-${message.role}`;
    const content = String(message.content || "");
    element.textContent = message.role === "assistant"
      ? content.replace(/^\[Development mock - not AI-generated\]\s*/, "")
      : content;
    messages.append(element);
  };

  const updateMode = (mode) => {
    const activeMode = mode || widget.dataset.mode || "mock";
    widget.dataset.mode = activeMode;
    disclosure.textContent = activeMode === "mock"
      ? "Development mock"
      : activeMode === "mock_fallback"
        ? "Local mock fallback"
        : "Configured AI provider";
    if (privacyDisclosure) {
      privacyDisclosure.hidden = activeMode === "mock";
      privacyDisclosure.textContent = activeMode === "mock"
        ? ""
        : "When the OpenAI-compatible provider is configured, saved activity summaries, recommendations, monthly check-in progress and recent chat messages are sent to that provider to prepare a reply. Avoid including sensitive details.";
    }
  };

  const parseResponse = async (response) => {
    let body;
    try {
      body = await response.json();
    } catch {
      throw new Error("EcoTrack returned an unreadable response. Please try again.");
    }
    if (!response.ok) {
      throw new Error(typeof body.detail === "string" ? body.detail : "The request could not be completed.");
    }
    return body;
  };

  const loadHistory = async () => {
    try {
      const response = await fetch("/api/v1/chat/history", { credentials: "same-origin" });
      const body = await parseResponse(response);
      updateMode(body.mode);
      messages.replaceChildren();
      if (body.data.length === 0) {
        const empty = document.createElement("p");
        empty.className = "chat-empty mb-0";
        empty.textContent = "Ask a question to get started. Responses will respect EcoTrack's verified data coverage.";
        messages.append(empty);
        return;
      }
      body.data.forEach(renderMessage);
      messages.scrollTop = messages.scrollHeight;
    } catch (error) {
      showError(error.message);
    }
  };

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (sending) return;
    clearError();
    if (!input.value.trim()) {
      showError("Enter a message before sending.");
      return;
    }
    sending = true;
    sendButton.disabled = true;
    input.disabled = true;
    sendButton.textContent = "Sending…";
    try {
      const response = await fetch("/api/v1/chat/messages", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken,
        },
        body: JSON.stringify({ content: input.value }),
      });
      const body = await parseResponse(response);
      updateMode(body.data.mode);
      const empty = messages.querySelector(".chat-empty");
      if (empty) empty.remove();
      renderMessage(body.data.user_message);
      renderMessage(body.data.assistant_message);
      input.value = "";
      messages.scrollTop = messages.scrollHeight;
    } catch (error) {
      showError(error.message);
    } finally {
      sending = false;
      sendButton.disabled = false;
      input.disabled = false;
      sendButton.textContent = "Send";
    }
  });

  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      if (!sending) form.requestSubmit();
    }
  });

  clearButton.addEventListener("click", async () => {
    if (!window.confirm("Clear all saved chat history for this account?")) return;
    clearError();
    clearButton.disabled = true;
    try {
      const response = await fetch("/api/v1/chat/history", {
        method: "DELETE",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": csrfToken },
      });
      await parseResponse(response);
      messages.replaceChildren();
      const empty = document.createElement("p");
      empty.className = "chat-empty mb-0";
      empty.textContent = "Ask a question to get started. Responses will respect EcoTrack's verified data coverage.";
      messages.append(empty);
    } catch (error) {
      showError(error.message);
    } finally {
      clearButton.disabled = false;
    }
  });

  loadHistory();
});
