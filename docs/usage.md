# Using Mampio

Sign in with a Django account. Every list, recipe, and article belongs to that user.

## Signing in

Sign in with your email address and password, with **Continue with Apple** or **Continue with Google**, or with a passkey (Face ID, fingerprint, or the device lock). A passkey is one more way to sign in, not a second step: password, Google, and Apple keep working on their own.

Mampio is for people aged 18 and over. Creating an account asks you to confirm **I confirm that I am at least 18 years old.**, on the sign-up form and also after your first sign-in with Apple or Google; without it no account is created. Signing in to an existing account does not ask.

- **Sign in with a passkey** below the Apple and Google buttons asks the browser for one of your passkeys.
- Where the browser supports it, clicking into the email field also lists your saved passkeys; picking one signs you in at once.
- Right after you sign in with your password, browsers that can (such as Safari 18, Chrome 136, or a password manager like 1Password) may offer to save a passkey for Mampio, or save one quietly. Nothing changes where they cannot.

A new password, whether you change it or reset it with **Forgot password?**, signs out every other browser and every phone with the Mampio app, and deletes your personal token for assistants and scripts. Create a new token in the [settings](#settings) and sign in again on your phone.

A reset with **Forgot password?** also removes your passkeys, your connected Google and Apple accounts, and an email address you had not confirmed yet, because somebody who got into your account may have added them. Sign in with the new password and add yours again; a Google or Apple account with the same email address connects by itself when you sign in with it.

To add a passkey yourself, use **Add a passkey** in the [settings](#settings). Shortly after signing in this asks only for Face ID or your fingerprint; later, Mampio first asks for your password again, or sends a code to your email address if your account has no password (signed up with Google or Apple only). In a browser that does not support passkeys, Mampio says so instead of offering them.

## Home page

The home page starts with **Today**: today's meals from the meal planner (breakfast, lunch, and dinner, or the meals chosen in the [settings](#settings)), and today's shopping list. A planned meal shows its recipe; an empty meal links to that day in the planner. The shopping list shows how many items are done, the next five open items and how many more are open, with **Go shopping** to open it. When several lists are dated today, the newest one is shown. Without a list for today, **Create today's list** starts one.

**This week** below shows the days from Monday to Sunday, with a small picture for each planned meal; today is highlighted. A day opens that day in the planner. When nothing is planned this week, **Plan your week** opens the planner instead. Further down are the three newest shopping lists (without today's list, which is already shown above) and the three newest recipes.

## Shopping lists

A list has a title, a date, an icon, and ordered items. An item has a name, a quantity, and a completed state.

- **Add item** opens the form for a new item and puts the cursor in its name. The form stays open while you add one item after another; × closes it again. Without JavaScript the form is always open.
- Drag the handle to reorder items or lists.
- Check an item off with the checkbox or by tapping its name. The name and quantity are then struck through.
- Items are grouped by department, in the order of your departments. Each department is one card with its item count; within it, open items come first and completed ones move to the end. A department whose items are all completed is marked done and disappears when completed items are hidden.
- Hide completed items, or delete every completed item after confirmation.
- Adding an item whose name already exists updates that row. Matching ignores case and extra spaces.
- Quantities with the same unit are added. `1 l` plus `2 l` becomes `3 l`, and `6` plus `2` becomes `8`. A decimal comma is accepted, so `1,5 kg` plus `0,5 kg` becomes `2 kg`.
- A different unit stays beside the others. `1 l` plus `500 ml` stays `1 l, 500 ml`, and `2 packs` plus `2` stays `2 packs, 2`.
- Adding the item again clears its completed state, so it returns to the open list.

A list's actions are **Hide completed**, **Delete completed**, **Edit list**, and **Delete list**. On phones they are icons in a bar across the bottom of the screen; from 768 px a row of icons under the list's header, with **Delete list** on the right. Holding or hovering an icon shows its name. From 992 px they are a labelled side bar beside the list that stays in view while you scroll, with **Add item** at the top.

## Articles

Every item name is saved once per user as an article. The item field suggests those names while typing.

Open **Edit articles** on the [settings](#settings) page to rename or delete an article. Deleting it removes the suggestion and leaves items already on a list unchanged.

## Recipes

A recipe has a title, a description, one picture, optional calories, protein, carbohydrates, fiber, fat (each for the whole dish), preparation time, and servings, ordered ingredients, and ordered cooking steps.

When a recipe has servings, its page shows **Servings** with − and + next to the ingredients. Changing the number recalculates every number in the quantities: `200 g` becomes `400 g`, `½ TL` becomes `1 TL`, `1–2 EL` becomes `2–4 EL`, and `1 Stück (ca. 100 g)` becomes `2 Stück (ca. 200 g)`. Text without numbers, such as `Nach Geschmack`, stays as it is. Fractions are shown as kitchen fractions (`1 ½`), decimals keep a comma, and amounts of ten or more are rounded to whole numbers. The stored recipe does not change; the page address keeps the chosen number (`?servings=4`), and **Add to a shopping list** copies the recalculated quantities.

- The picture is a file uploaded in the app (drag it onto the image area or choose it; on a phone this offers the camera and photos), or an image URL from the app, the API, MCP, or JSON import. Mampio downloads an image URL once when the recipe is saved and stores it like an uploaded file; pages never load pictures from other servers. An uploaded file wins over a URL sent in the same save. An uploaded file must be a JPEG, PNG, WebP or GIF image of at most 20 MB and 50 megapixels. Mampio stores a re-encoded copy of every picture, scaled down to at most 1600 px per side and without its metadata, such as the place a photo was taken. When the download fails (the address is unreachable or not allowed, the file is larger than 5 MB, or it is not a JPEG, PNG, WebP or GIF image), the recipe is still saved without a picture and the app shows a warning.
- **Generate picture** on the page of a recipe without a picture has an AI (Google's Gemini) make a photo of the dish. Only the title and the ingredient names are sent. The picture is marked **AI-generated** on the recipe's page, in the recipe overview, and on the public page of a shared recipe. **Generate again** replaces it; a picture of your own is never replaced. Up to 3 pictures a day are possible per user by default (the operator can change this for each user); the number left today is shown beside the button, and at the limit the button is disabled until the next day. With a limit of 0 it stays disabled and says that generating pictures is not enabled for the account. A connected AI assistant can generate pictures too, for example right after it created a recipe. The button is missing when the server has no key for Gemini (see {doc}`installation`).
- An ingredient has a name and a quantity, in the same way a shopping-list item does.
- A step is one block of text. Drag the handle to reorder ingredients or steps.
- On a recipe’s page, wider screens show the ingredients in two columns (from 768 px) or three (from 1200 px), read top to bottom. From 1400 px the steps fill two columns, numbered top to bottom, and steps side by side are equally tall.
- **Add to a shopping list** beside the back button opens a modal to choose an existing list or name a new one. **Add to list** copies the ingredients onto a shopping list that belongs to the same user. Choose an existing list, or enter a title to create one for today.

### Cooking mode

**Cook** on a recipe’s page opens the cooking mode: a calm, full-screen view for the kitchen with large type. Each step is one card with its number and a progress bar for all steps. Swipe sideways to the next or previous card, or use **Previous** and **Next** (on phones, arrow buttons pinned to the bottom of the screen) or the left and right arrow keys. On the last step, **Done** goes back to the recipe; so does the × in the top-right corner. The page address keeps the current step (`?step=3`), so a reload stays where you are.

With a keyboard: on a recipe’s page, **C** (German: **K**) opens the cooking mode. In the cooking mode, the left and right arrow keys move between steps, **D** (German: **F**) finishes on the last step, and **Esc** goes back to the recipe. Hovering a button shows its key.

**Ingredients** above the cards opens the list with quantities, in two or three columns on wider screens like on the recipe page. At the bottom of each step card, right-aligned, chips show the ingredients its text names (screen readers announce them as **You need**), with the quantity the step gives ("2 EL", "¼–½ TL", "½" for "einer halben", **remaining** for "den restlichen"). Without a quantity in the step, the chip shows the full quantity; when other steps use the ingredient too, the name comes first and the full quantity follows in small type ("Olivenöl of 3 EL"), because the step needs only a part of it. A full quantity without a number ("nach Geschmack") is then left out. Salt and pepper are left out. The match is a guess from the text: compounds that mean the same ingredient match (Tomaten and Cherrytomaten, Knoblauch and Knoblauchzehe), compounds with another meaning do not (Paprika and Paprikapulver, Tomaten and Tomatenmark), and of two ingredients with the same name a step shows the one whose other words stand next to it ("heißer Gemüsebrühe") or whose quantity fits. The recipe page lists the same ingredient names under each step. Tap an ingredient, in the list or under a step, to strike it through once it is in the pot; nothing is saved, and a reload clears the marks. Striking it through marks it in the list and under every step at once. While the cooking mode is open, the screen stays on where the browser supports it. A recipe without steps shows its ingredients instead.

### Sharing a recipe

**Share** on a recipe's page opens the share dialog. **Create link** gives the recipe a public link (`https://app.mampio.com/r/<code>/`, with a long random code). Anyone who has the link sees a read-only page with the title, description, picture, nutrition facts, ingredients, and steps, without signing in. The page shows nothing else from your account: not your name or email address, not your other recipes, lists, or meal plan. Search engines are asked not to index it.

A picture that Mampio downloaded from an image URL is not published, because it is usually someone else's photo: the public page and the previews show the Mampio picture instead. Uploaded and AI-generated pictures are shown.

For a recipe with such a picture, the dialog has the box **Share with the picture**. It is checked by default, and you can change it before creating the link and at any time while the recipe is shared; the link stays the same, and Mampio remembers the choice when you stop sharing. Without the picture, the public page and the previews show the Mampio picture. A warning below the box reminds you to share only a picture you are allowed to publish: other people's photos are usually protected by copyright. For an AI-generated picture it says that the picture was generated, that it may infringe the rights of others, and that you should check it first, with a link to the privacy policy. Leaving the picture out removes it from the page, but does not lock the picture file: someone who already has the file's own address can still open it, and social networks may keep a preview they loaded earlier.

The dialog shows the link with **Copy link**, a **Share…** button for the phone's share sheet (where the browser offers one), and buttons that open the share pages of Facebook, LinkedIn, X, WhatsApp, Telegram, and Pinterest in a new tab. Previews on these networks show the recipe's title, description, and picture; a recipe without a picture of its own shows the Mampio picture. The share buttons are plain links: the recipe page loads nothing from these networks.

**Stop sharing** in the same dialog removes the link at once: the old link answers "not found", also where it was already posted. **Create link** afterwards makes a new, different link. Changes to the recipe show on its public page right away. Deleting the recipe also ends sharing.

**Report recipe** at the end of the public page opens an email to the operator of Mampio with the address of the page, so that visitors can report abuse.

## Editing

The editors (a recipe, a shopping list, articles, departments) and the pages for a new recipe or list share their actions. From 992 px they are a side bar beside the form that stays in view while you scroll: **Save** (**Create** on the pages for a new recipe or list), the editor's add buttons (such as **Ingredient** and **Step**), and in the recipe and list editors **Delete**. Below 992 px, a bar with **Discard** and **Save** slides in at the bottom of the screen once you change something; **Delete** then sits below the form.

**Save** stays grey until something has changed. **Discard** appears with the first change and puts the form back as it was, without leaving the page. The back link above the form leaves the editor; with unsaved changes it asks first, and so do reloading and closing the page. Without JavaScript the editors keep plain **Save** and **Cancel** buttons.

## Meal planner

The recipe overview shows the recipes as cards, one column on phones, two from 768 px and three from 1400 px. Its search updates the cards while you type, without reloading the page: every word must occur in the title, the description, or an ingredient name, in any order and capitalization; cooking steps are not searched. **Favorites only** narrows the cards the same way, **Reset filters** clears both, and the page address keeps the search (`?q=tofu`), so the back button and a reload show the same cards. Without JavaScript, **Search** reloads the page with the results.

The recipe overview also offers cart and calendar buttons in the top-right corner of each recipe picture. They open the shopping-list and planner dialogs for that recipe.

On a recipe’s detail page, **Cook**, **Plan recipe**, **Add to a shopping list**, **Share**, **Download PDF**, **Edit recipe**, and **Delete recipe** are on one line. On phones they are icons in a bar across the bottom of the screen that stays while you scroll, without **Download PDF**; holding or hovering an icon shows its name. From 768 px they are a row of buttons under the recipe's picture, with **Delete recipe** on the right; up to 992 px only **Cook** keeps its label next to the icon. From 992 px they are a labelled side bar beside the recipe that stays in view while you scroll. **Plan recipe** opens a modal with the same native datepicker used for shopping lists. Select a date and a meal (**Dinner** unless you choose **Breakfast** or **Lunch**), then **Add to planner**. The selected week opens with the recipe planned for that meal. An existing recipe for that meal is replaced; the modal explains this before saving. The other meals of the day stay as they are. **Cancel** leaves the plan unchanged.

Open **Meal planner** in the navigation to plan breakfast, lunch, and dinner for each day from Monday through Sunday. Each meal holds one recipe, and the top of the page counts the planned meals of the week. The planner shows only the meals chosen in the [settings](#settings). The arrows switch weeks; **Current week** returns to this week. Empty meals and days are allowed. Plans made before a day had three meals are shown as dinner.

The recipe search matches like the search of the recipe overview: every word must occur in the title, the description, or an ingredient name, in any order and capitalization; cooking steps are not searched. When a recipe matches by an ingredient, its suggestion names that ingredient below the title. An empty meal shows **Add breakfast**, **Add lunch**, or **Add dinner**; it opens the recipe search, and Esc, a click elsewhere, or opening another meal closes it again. Choosing a suggestion saves it for that meal at once; you can also select a suggestion with the arrow keys and Enter. Without JavaScript, the meal is saved with its save button and the week reloads. A planned meal shows the linked recipe and a button to remove it, which brings back the recipe selection for that meal only.

Under **Create shopping list from plan**, choose an existing shopping list or enter a new list title. All ingredients from every planned meal of the selected week are copied to that list using the usual quantity-merging rules. Meals switched off in the settings are left out. Planning a recipe twice adds its ingredients twice. Empty meals contribute nothing. An entirely empty week cannot create a list. Creating the list again adds the ingredients again.

## Settings

The user menu shows your name, or your email address when you have entered none in the settings. It holds **Settings**, **Help** and **Log out**. The settings page has one card per topic, in two columns of equally tall cards on wide screens and one column on tablets and phones:

- **Meals**: choose which of breakfast, lunch, and dinner you plan. The meal planner, its count of planned meals, the home page, and the shopping list created from a week use only these meals. Each change is saved at once (without JavaScript, with **Save**). At least one meal stays selected. Switching a meal off keeps its planned recipes; they come back when you switch it on again. The API and MCP keep reading and writing all three meals.
- **Language**: choose **Deutsch** or **English**.
- **Shopping**: **Edit articles** and **Edit departments**. Opened from a shopping list, both return to that list.
- **Data**: **Import JSON** and **Export JSON**.
- **API & assistants**: your personal token for the REST API and the MCP server. **Create token** makes one and shows it with a **Copy** button, only this once: Mampio keeps just a hash of it and cannot show it again. Afterwards the card says when the token was created. **Create new token** replaces it: as the card warns, the old token stops working at once, so every assistant and script that used it needs the new one. **Delete token** removes it. Creating a token asks for your password again (or send a code to your email address if your account has no password) unless you signed in or confirmed within the last five minutes. A link leads to the [help page](#help), which shows how to connect each client.
- **Sign-in**: your passkeys, each with a bin icon to remove it (for example when a phone is lost; it asks before removing), a small **Add a passkey** link, and your connected Google and Apple accounts. **Manage connected accounts** lists them with a **Remove** button each, which asks for confirmation; Mampio refuses to remove your last way to sign in when your account has no password. Connecting or removing an account, like changing your email address, asks for your password again unless you just signed in. **Signed-in apps** lists every phone signed in to the Mampio app, by device name and date; the sign-out icon signs that device out at once, for example when it is lost.
- **Account**: your email address, **Change email address**, **Change password**, your **Name**, **Log out**, and **Delete account**. The name is optional: enter one and choose **Save**, change it any time, or save an empty field to delete it. The user menu shows it instead of your email address. Only you and the operator see it, and the app, the API, and MCP do not show it. Mampio never takes it from Google or Apple; an account from before may still show the name that came from there. An account has one email address: Mampio sends a link to the new one, and it replaces the old one once you open the link; until then you can send the link again (after a few minutes) or cancel the change. Mampio also sends an email when the password, a passkey, or a connected account changes, and tells the old address about a new one, so you notice changes you did not make. An account that signs in only with Google, Apple, or a passkey shows **Set password** instead.

## Help

Open **Help** in the user menu. Its first section, **Connect an AI assistant**, shows in one tab per client how to connect Mampio: **Claude (web, desktop & phone)** (a custom connector, added once for all Claude apps; [step-by-step guide](https://mampio.com/help/claude.html)), **Claude Code**, **Codex**, **ChatGPT** (a private custom GPT with an action), **Other MCP client**, and the **REST API**. The examples contain the real addresses of this installation and show `<your-token>` in place of the token. Put in the token you copied when you created it; a link leads to the settings to create one. The page remembers the last tab in the browser. See {doc}`mcp` and {doc}`api`.

The second section, **Keyboard shortcuts**, lists the keys of the recipe page and the [cooking mode](#cooking-mode) in the interface language (**C** and **D** in English, **K** and **F** in German, the same letters the buttons show), and the arrow keys, Enter and Esc for the suggestions while you type an article on a shopping list or a recipe in the meal planner.

## Deleting your account

Open **Settings** in the user menu and choose **Delete account**. The page lists what is removed for good: shopping lists and their items, articles, departments, recipes with uploaded images, the meal plan, API tokens and MCP access, signed-in apps, and the account itself. The Mampio app offers the same under its settings. It cannot be undone, so export your lists and recipes as JSON first if you want to keep them.

Confirm with your current password. An account without a password (signed up with Google or Apple only) confirms with its email address instead. If you chose *Hide My Email* when you signed up with Apple and have no password, type the word **DELETE** (in German **LÖSCHEN**), because nobody knows that random address by heart. A wrong confirmation deletes nothing. After deleting, you are logged out and see the login page.

If your account is connected with Apple, Mampio also ends the connection there. When that is not possible, for example because you had signed in with your password, the login page asks you to remove Mampio in the settings of your Apple Account yourself.

## Web application

- Django 6.1 templates and class-based views. HTMX updates items in place. SortableJS is used only for reordering.
- Bootstrap 5.3, with touch targets large enough for a phone.
- Supported browsers: current versions of Chrome, Edge, Firefox, and Safari (macOS and iOS). New code uses only web features that are [Baseline Widely available](https://web.dev/baseline).
- English source strings. The interface follows the browser language: English when the browser prefers English, German otherwise. A language chosen in the app wins over the browser language and is kept in a cookie: signed in, the **Language** card of the settings lists **Deutsch** and **English** and marks the current one; signed out (sign-in, sign-up, and password pages), the footer has the same choice. Choosing reloads the current page in that language. English dates are day-first ("14 Dec 2026", "1 November 2026"); German dates use the German format ("14.12.2026", "1. November 2026").
- Django accounts, login, logout, and the Django admin.
- Links to the website in the active language (the chosen one, if any): every page, signed in or not, ends with the same footer as the website: a sentence that Mampio is open source and built with Django, 🤖 and ❤️ (hovering or focusing either emoji sends up a small sign: "Beep!" and "Ba-dum", in German "Bumbum"), and links to the mampio.com **Website**, its **Blog** and **Help**, the **Documentation**, the **Roadmap**, **Imprint**, **Privacy** policy and **Terms of use**, and **Feedback**, which opens the issue forms on GitHub (issues there are public); the shared recipe page has the same footer. The sign-up form notes that signing up accepts the terms of use and links the privacy policy.
- JSON import at `/import/` and `/recipes/import/`. JSON export at `/export/`. See {doc}`json`.
