# Mampio in ChatGPT

ChatGPT's MCP connectors cannot send a Bearer token, so Mampio connects to ChatGPT as an **action** of a private
custom GPT on the REST API. Creating a GPT needs a paid ChatGPT plan. The web app shows the same steps with the
real addresses under **Help → Connect an AI assistant → ChatGPT**.

## Configure the GPT

1. Create a token in Mampio under **Settings → API & assistants**.
2. In ChatGPT, open **GPTs** and choose **Create**, then **Configure** and **Create new action**.
3. Choose **Import from URL** and enter `https://app.mampio.com/api/v1/schema/chatgpt/`. This reduced schema
   has at most 30 operations and the server URL, as ChatGPT requires (see `docs/api.md`, ChatGPT actions).
4. Under **Authentication**, choose **API Key** with auth type **Bearer** and paste the token. ChatGPT sends
   it as `Authorization: Bearer <token>`; the older `Token <token>` scheme is no longer accepted.
5. Paste the instructions below and test an action, for example `shopping_lists_list`, in the editor.

Keep the GPT private. Anyone allowed to use it acts through the configured Mampio account. A new token in
Mampio stops the old one at once; paste the new one into the action then.

## Suggested GPT instructions

```text
Use Mampio only when the user explicitly asks to read or change shopping
lists, recipes or the meal plan. Before creating a list or a recipe, confirm
any missing title, date, or unclear item. Use ISO dates (YYYY-MM-DD). Do not
claim that something was saved until the action returned successfully.
Never reveal or request the API token.
```
