// The one conversation id shared by the typed Ask panel and the microphone button. In memory only: never
// localStorage or cookies, so a reload starts a fresh conversation.
let current = null;

export const getConversationId = () => current;
export const setConversationId = (id) => { current = id || null; };
