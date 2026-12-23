"""Browser tests for the CS-specific parts of the admin page

Each test is recorded as a video in browser-videos/.
"""

import pytest
from playwright.async_api import async_playwright, expect

from jupyterhub.notifier import Notifier

from .test_browser import open_admin_page

pytestmark = pytest.mark.browser

TEMPLATES = [
    {
        "name": "Maintenance",
        "subject": "Maintenance notice",
        "body": "The service will be down.",
        "default": True,
    },
    {
        "name": "Reminder",
        "subject": "Reminder",
        "body": "Please stop unused servers.",
    },
]


@pytest.fixture
async def _browser():
    async with async_playwright() as playwright:
        # slow down so that the recorded videos can be followed
        browser = await playwright.firefox.launch(headless=True, slow_mo=500)
        yield browser


@pytest.fixture
async def browser(request, _browser):
    context = await _browser.new_context(
        record_video_dir=request.config.rootpath / "browser-videos",
        record_video_size={"width": 1280, "height": 720},
        viewport={"width": 1280, "height": 720},
    )
    context.set_default_timeout(30_000)
    expect.set_options(timeout=30_000)
    page = await context.new_page()
    yield page
    await context.close()
    await page.video.save_as(
        request.config.rootpath / "browser-videos" / f"{request.node.name}.webm"
    )
    await page.video.delete()


class RecordingNotifier(Notifier):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.sent = []

    async def notify(self, handler, to, title, body):
        self.sent.append((sorted(u.name for u in to), title, body))


@pytest.fixture
def notifier(app):
    original = app.notifier
    app.notifier = RecordingNotifier(parent=app, templates=TEMPLATES)
    yield app.notifier
    app.notifier = original


@pytest.fixture
def create_user_with_mail(app, create_user_with_scopes):
    def create(mail_address):
        user = create_user_with_scopes("self")
        user.orm_user.mail_address = mail_address
        app.db.commit()
        return user

    return create


def user_row(browser, user):
    return browser.locator("tr.user-row").filter(
        has=browser.get_by_test_id("user-row-name").get_by_text(user.name, exact=True)
    )


def check_all(browser):
    return browser.locator("td:has(#send-notification) input[type=checkbox]")


async def test_mail_address_column(
    app, browser, admin_user, create_user_with_mail, create_user_with_scopes
):
    user_with_mail = create_user_with_mail("with-mail@example.com")
    user_without_mail = create_user_with_scopes("self")
    await open_admin_page(app, browser, admin_user)

    mail_cell = user_row(browser, user_with_mail).get_by_test_id("user-row-mail")
    await expect(mail_cell).to_have_text("with-mail@example.com")
    checkbox = mail_cell.get_by_role("checkbox")

    no_mail_cell = user_row(browser, user_without_mail).get_by_test_id("user-row-mail")
    await expect(no_mail_cell).to_have_text("-")
    await expect(no_mail_cell.get_by_role("checkbox")).to_have_count(0)

    notify = browser.get_by_role("button", name="Notify")
    await expect(notify).to_be_disabled()
    await checkbox.check()
    await expect(notify).to_be_enabled()
    await checkbox.uncheck()
    await expect(notify).to_be_disabled()

    await check_all(browser).check()
    await expect(checkbox).to_be_checked()
    await expect(notify).to_be_enabled()
    await check_all(browser).uncheck()
    await expect(checkbox).not_to_be_checked()
    await expect(notify).to_be_disabled()


async def test_send_notification(
    app, browser, admin_user, notifier, create_user_with_mail
):
    users = [
        create_user_with_mail("first@example.com"),
        create_user_with_mail("second@example.com"),
    ]
    await open_admin_page(app, browser, admin_user)

    await check_all(browser).check()
    await browser.get_by_role("button", name="Notify").click()
    dialog = browser.get_by_role("dialog")
    await expect(dialog).to_contain_text("Send Notification")
    subject = dialog.locator(".notification-title-input")
    body = dialog.locator(".notification-body-input")

    # the default template is filled in
    await expect(subject).to_have_value("Maintenance notice")
    await expect(body).to_have_value("The service will be down.")

    await dialog.get_by_role("combobox").select_option("Reminder")
    await dialog.get_by_role("button", name="Set").click()
    await expect(subject).to_have_value("Reminder")
    await expect(body).to_have_value("Please stop unused servers.")

    await dialog.get_by_role("button", name="Insert to body").click()
    await expect(body).to_have_value(
        "Please stop unused servers.\nPlease stop unused servers."
    )

    await subject.fill("Reminder from the admin")
    async with browser.expect_response(
        lambda r: r.request.method == "PUT" and "/api/notifications" in r.url
    ) as response_info:
        await dialog.get_by_role("button", name="Send").click()
    response = await response_info.value
    assert response.status == 200
    await expect(dialog).to_have_count(0)

    assert notifier.sent == [
        (
            sorted(u.name for u in users),
            "Reminder from the admin",
            "Please stop unused servers.\nPlease stop unused servers.",
        )
    ]


async def test_edit_mail_address(app, browser, admin_user, create_user_with_scopes):
    user = create_user_with_scopes("self")
    await open_admin_page(app, browser, admin_user)

    await user_row(browser, user).get_by_role("button", name="Edit User").click()
    await browser.get_by_test_id("edit-mail-address-input").fill("edited@example.com")
    await browser.get_by_test_id("submit").click()

    await expect(user_row(browser, user).get_by_test_id("user-row-mail")).to_have_text(
        "edited@example.com"
    )
    app.db.refresh(user.orm_user)
    assert user.orm_user.mail_address == "edited@example.com"


async def test_sort_by_mail_address(app, browser, admin_user, create_user_with_mail):
    create_user_with_mail("b@example.com")
    create_user_with_mail("a@example.com")
    create_user_with_mail("c@example.com")
    await open_admin_page(app, browser, admin_user)
    mail_checkboxes = browser.locator(".mail-address-checkbox")
    mail_cells = browser.get_by_test_id("user-row-mail").filter(has=mail_checkboxes)

    await browser.get_by_test_id("mail-sort").click()
    await expect(mail_cells).to_have_text(
        ["a@example.com", "b@example.com", "c@example.com"]
    )
    await browser.get_by_test_id("mail-sort").click()
    await expect(mail_cells).to_have_text(
        ["c@example.com", "b@example.com", "a@example.com"]
    )
