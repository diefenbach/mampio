"""Browser tests that pending forms lock their drafts and restore them, including an image, after a
failure.
"""

import io
import re

from PIL import Image
import pytest
from playwright.sync_api import expect

from list_page import open_item_form
from mampio.models import ShoppingList
from mampio.services import create_recipe

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def assert_editor_locked(*controls):
    """While a save or cancel is pending the editor is inert: nothing can be used, yet nothing turns grey."""
    for control in controls:
        expect(control).to_be_enabled()
        assert control.evaluate("element => element.closest('[inert]') !== null")


def assert_editor_unlocked(*controls):
    for control in controls:
        expect(control).to_be_enabled()
        assert control.evaluate("element => element.closest('[inert]') === null")


@pytest.mark.parametrize('kind', ['recipes', 'lists', 'items'])
@pytest.mark.parametrize('failure', ['server', 'network'])
def test_pending_forms_lock_drafts_and_restore_after_failure(authenticated_page, user, live_server, kind, failure):
    page = authenticated_page
    if kind == 'recipes':
        record = create_recipe(user, title='Soup', ingredients=[{'name': 'Onion'}])
    else:
        record = ShoppingList.objects.create(user=user, title='Market')
    path = f'/{"lists" if kind == "items" else kind}/{record.pk}/'
    page.goto(live_server.url + path + ('' if kind == 'items' else 'edit/'))
    if kind == 'items':
        open_item_form(page)
    field = page.get_by_role('combobox', name='Item', exact=True) if kind == 'items' else page.get_by_label('Title', exact=True)
    field.fill('Submitted draft')
    held = []
    page.route('**' + path + ('items/' if kind == 'items' else 'edit/'), lambda route: held.append(route))
    page.get_by_role('button', name='Add' if kind == 'items' else 'Save', exact=True).first.click()
    if kind == 'items':
        expect(field).to_be_disabled()
    else:
        expect(page.locator('main[inert]')).to_have_count(1)
        assert_editor_locked(field)
    assert len(held) == 1
    if kind != 'items':
        cancel = page.get_by_role('link', name='Cancel', exact=True).first
        cancel.click(force=True)
        expect(page).to_have_url(live_server.url + path + 'edit/')
        assert len(held) == 1
    if failure == 'network':
        held[0].abort()
    else:
        held[0].fulfill(status=500, body='Save failed')
    expect(page.locator('#save-error')).to_be_visible()
    if kind == 'items':
        expect(field).to_be_enabled()
    else:
        expect(page.locator('main[inert]')).to_have_count(0)
        assert_editor_unlocked(field)
    expect(field).to_have_value('Submitted draft')
    page.unroute_all()
    page.get_by_role('button', name='Add' if kind == 'items' else 'Save', exact=True).first.click()
    if kind == 'items':
        expect(page.locator('.shopping-item')).to_contain_text('Submitted draft')
        expect(field).to_have_value('')
        expect(page.locator('#save-error')).to_be_hidden()
    else:
        expect(page.get_by_role('heading', name='Submitted draft', exact=True)).to_be_visible()



def test_image_survives_validation_and_corrected_save(authenticated_page, user, live_server, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    recipe = create_recipe(user, title='Soup')
    page = authenticated_page
    page.goto(f'{live_server.url}/recipes/{recipe.pk}/edit/')
    picture = io.BytesIO()
    Image.new('RGB', (2, 2), 'red').save(picture, format='PNG')
    page.get_by_label('Image', exact=True).set_input_files({'name': 'draft.png', 'mimeType': 'image/png', 'buffer': picture.getvalue()})
    page.get_by_label('Title', exact=True).fill('')
    page.locator('#recipe-editor-form').evaluate('form => { form.noValidate = true; }')
    page.get_by_role('button', name='Save', exact=True).first.click()
    expect(page.get_by_role('alert')).to_contain_text('Your changes have not been saved.')
    assert page.get_by_label('Image', exact=True).evaluate('input => input.files.length') == 1
    page.get_by_label('Title', exact=True).fill('Corrected soup')
    page.get_by_role('button', name='Save', exact=True).first.click()
    expect(page.get_by_role('heading', name='Corrected soup', exact=True)).to_be_visible()
    recipe.refresh_from_db()
    assert recipe.image and recipe.image.storage.exists(recipe.image.name)


@pytest.mark.parametrize('kind', ['recipes', 'lists'])
@pytest.mark.parametrize('outcome', ['delayed', 'failed'])
def test_pending_cancel_locks_editor_until_it_completes(authenticated_page, user, live_server, kind, outcome):
    """Edits made while Cancel is in flight would be silently replaced by its response."""
    page = authenticated_page
    if kind == 'recipes':
        record = create_recipe(user, title='Soup', ingredients=[{'name': 'Onion'}])
    else:
        record = ShoppingList.objects.create(user=user, title='Market')
    path = f'/{kind}/{record.pk}/'
    page.goto(live_server.url + path + 'edit/')
    title = page.get_by_label('Title', exact=True)
    add_row = page.locator('[data-editor-add]').first
    expect(add_row).to_be_enabled()
    title.fill('Draft before cancel')
    held = []
    page.route('**' + path, lambda route: held.append(route))
    page.get_by_role('link', name='Cancel', exact=True).first.click()
    expect(page.locator('main[inert]')).to_have_count(1)
    assert len(held) == 1
    assert_editor_locked(title, add_row, page.get_by_role('button', name='Save', exact=True).first)
    if outcome == 'failed':
        held[0].abort()
        expect(page.locator('main[inert]')).to_have_count(0)
        assert_editor_unlocked(title, add_row)
        expect(title).to_have_value('Draft before cancel')
        title.fill('Draft after failed cancel')
        expect(title).to_have_value('Draft after failed cancel')
    else:
        held[0].continue_()
        expect(page).to_have_url(live_server.url + path)
        expect(page.locator('#recipe-editor-form, #list-editor-form')).to_have_count(0)


@pytest.mark.parametrize('kind', ['recipes', 'lists'])
def test_slow_save_shows_a_spinner_on_the_save_button(authenticated_page, user, live_server, kind):
    """A quick save shows nothing; only a save that takes a moment marks its button as busy."""
    page = authenticated_page
    if kind == 'recipes':
        record = create_recipe(user, title='Soup')
    else:
        record = ShoppingList.objects.create(user=user, title='Market')
    path = f'/{kind}/{record.pk}/'
    page.goto(live_server.url + path + 'edit/')
    held = []
    page.route('**' + path + 'edit/', lambda route: held.append(route))
    save = page.locator('#editor-actions').get_by_role('button', name='Save', exact=True)
    save.click()
    assert not save.evaluate("button => button.classList.contains('is-pending')")
    expect(save).to_have_class(re.compile(r'\bis-pending\b'))
    expect(save.locator('.bi')).to_be_hidden()
    held[0].abort()
    expect(save).not_to_have_class(re.compile(r'\bis-pending\b'))
    expect(save.locator('.bi')).to_be_visible()
