"""Browser tests of keyboard use: focus after removing rows or completing items, composing text, and keyboard
reordering.
"""

import pytest
from playwright.sync_api import expect

from mampio.models import Recipe, ShoppingItem, ShoppingList
from mampio.services import create_recipe

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.mark.parametrize('index', [0, 1, 2])
def test_removed_row_moves_focus(authenticated_page, user, live_server, index):
    recipe = create_recipe(user, title='Soup', ingredients=[{'name': name} for name in ['Onion', 'Salt', 'Water']])
    page = authenticated_page
    page.goto(f'{live_server.url}/recipes/{recipe.pk}/edit/')
    section = page.locator('[data-editor-lines="ingredients"]')
    rows = section.locator('.editor-line:not([hidden])')
    rows.nth(index).get_by_role('button', name='Remove ingredient', exact=True).press('Enter')
    expected = 'Salt' if index == 0 else 'Water' if index == 1 else 'Salt'
    expect(rows.get_by_label('Ingredient', exact=True)).to_have_count(2)
    assert page.evaluate('document.activeElement.value') == expected
    for _ in range(2):
        rows.first.get_by_role('button', name='Remove ingredient', exact=True).press('Enter')
    expect(section.get_by_role('button', name='Add ingredient', exact=True)).to_be_focused()



def test_planner_ignores_composing_enter(authenticated_page, user, live_server):
    create_recipe(user, title='Soup')
    page = authenticated_page
    page.goto(f'{live_server.url}/planner/')
    page.locator('.planner-meal-add summary').first.click()
    search = page.locator('.recipe-search').first
    search.fill('Sou')
    search.press('ArrowDown')
    assert search.evaluate("input => input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', isComposing: true, bubbles: true, cancelable: true}))")
    expect(search).to_have_value('Sou')
    expect(page.locator('.recipe-field select').first).to_have_value('')



@pytest.mark.parametrize('kind', ['lists', 'recipes'])
def test_keyboard_reorder_persists_and_rolls_back(authenticated_page, user, live_server, kind):
    model = Recipe if kind == 'recipes' else ShoppingList
    for title in ['First', 'Second', 'Third']:
        model.objects.create(user=user, title=title)
    page = authenticated_page
    page.goto(f'{live_server.url}/{kind}/')
    page.locator('[data-edit-toggle]').click()
    cards = page.locator('[data-card-reorder] > [data-list-id]')
    original = cards.evaluate_all('nodes => nodes.map(node => node.dataset.listId)')
    first = page.locator(f'[data-list-id="{original[0]}"]')
    expect(first.get_by_role('button', name='Move up', exact=True)).to_be_disabled()
    first.get_by_role('button', name='Move down', exact=True).press('Enter')
    expect(cards.first).to_have_attribute('data-list-id', original[1])
    expect(page.locator('[data-card-reorder]')).not_to_have_attribute('aria-busy', 'true')
    page.reload()
    expect(cards.first).to_have_attribute('data-list-id', original[1])
    page.locator('[data-edit-toggle]').click()
    page.route('**/reorder/', lambda route: route.fulfill(status=500, body='Failed'))
    first.get_by_role('button', name='Move up', exact=True).press('Space')
    expect(page.locator('#save-error')).to_be_visible()
    expect(cards.first).to_have_attribute('data-list-id', original[1])
    expect(first.get_by_role('button', name='Move up', exact=True)).to_be_focused()


def open_list_with_items(page, user, live_server, names, *, hide_completed):
    shopping_list = ShoppingList.objects.create(user=user, title='Groceries', hide_completed_items=hide_completed)
    for position, name in enumerate(names):
        ShoppingItem.objects.create(shopping_list=shopping_list, name=name, position=position + 1)
    page.goto(f'{live_server.url}/lists/{shopping_list.pk}/')
    return shopping_list


def item_toggle(page, name):
    item = page.locator('.shopping-item', has_text=name)
    return item.get_by_role('button', name='Toggle completed', exact=True)


def complete_with_keyboard(page, name):
    """Press Enter on the item's toggle and wait until HTMX has settled the new items, so their
    buttons respond to the next key press.
    """
    waiter = page.evaluate_handle(
        "({settled: new Promise(resolve => document.body.addEventListener('htmx:afterSettle', resolve, {once: true}))})"
    )
    item_toggle(page, name).press('Enter')
    page.evaluate('waiter => waiter.settled.then(() => true)', waiter)


def test_completing_visible_item_keeps_focus_on_its_toggle(authenticated_page, user, live_server):
    page = authenticated_page
    open_list_with_items(page, user, live_server, ['Milk', 'Bread'], hide_completed=False)
    complete_with_keyboard(page, 'Milk')
    expect(page.locator('.shopping-item.checked', has_text='Milk')).to_be_visible()
    expect(item_toggle(page, 'Milk')).to_be_focused()


def test_completing_hidden_item_moves_focus_to_next_item(authenticated_page, user, live_server):
    page = authenticated_page
    open_list_with_items(page, user, live_server, ['Milk', 'Bread', 'Eggs'], hide_completed=True)
    complete_with_keyboard(page, 'Bread')
    expect(page.locator('.shopping-item', has_text='Bread')).to_be_hidden()
    expect(item_toggle(page, 'Eggs')).to_be_focused()


def test_completing_last_hidden_item_moves_focus_back_then_to_show_completed(authenticated_page, user, live_server):
    page = authenticated_page
    open_list_with_items(page, user, live_server, ['Milk', 'Bread'], hide_completed=True)
    complete_with_keyboard(page, 'Bread')
    expect(item_toggle(page, 'Milk')).to_be_focused()
    complete_with_keyboard(page, 'Milk')
    expect(page.get_by_role('button', name='Show completed', exact=True)).to_be_focused()
