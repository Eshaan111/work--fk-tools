"""Open a Flipkart FSN and size, then fill the latch-on form from Excel."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
import queue
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from urllib.parse import parse_qs, urlencode, urlsplit

from selenium import webdriver
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service
from selenium.webdriver.support.ui import WebDriverWait

from latchin_form import TEMPLATE_PATH, demo_values, fill_latchin_form, load_latchin_row, row_key, validate_values
from latchin_paths import APP_ROOT


DEFAULT_FSN = "JEAHT5NAH4XGZA7W"
OPENING_TIMEOUT = 20


class OpeningTaskUnavailable(ValueError):
    """No usable opening control was reached; leave the task pending."""
PROJECT_ROOT = APP_ROOT


def normalize_fsn(value: str) -> str:
    fsn = value.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{16}", fsn):
        raise ValueError("Enter a 16-character FSN containing only letters and numbers.")
    return fsn


def product_url(fsn: str) -> str:
    return "https://seller.flipkart.com/index.html#dashboard/listings/product/na?" + urlencode(
        {"fsn": normalize_fsn(fsn), "marketPlaceFilter": "FLIPKART"}
    )


def check_add_variant(driver, fsn: str, timeout: float = 30) -> bool:
    """Return whether this FSN's visible ADD VARIANT link appears in time."""
    fsn = normalize_fsn(fsn)
    selector = f'a.addVariantModalLink[data-productid="{fsn}"]'

    def read_status(browser):
        try:
            controls = browser.find_elements(By.CSS_SELECTOR, selector)
            return any(
                control.is_displayed()
                and " ".join(control.text.split()).upper() == "ADD VARIANT"
                for control in controls
            )
        except StaleElementReferenceException:
            pass
        return False

    try:
        return bool(WebDriverWait(driver, timeout).until(read_status))
    except TimeoutException:
        return False


def read_product_title(driver, fsn: str, timeout: float = 10) -> str:
    """Read the productTitle link belonging to the requested FSN."""
    fsn = normalize_fsn(fsn)

    def find_title(browser):
        try:
            for link in browser.find_elements(By.CSS_SELECTOR, "div.productTitle a[href]"):
                href = link.get_attribute("href") or ""
                if parse_qs(urlsplit(href).query).get("pid") != [fsn]:
                    continue
                title = " ".join(link.text.split())
                if link.is_displayed() and title:
                    return title
        except StaleElementReferenceException:
            pass
        return False

    try:
        return WebDriverWait(driver, timeout).until(find_title)
    except TimeoutException:
        return ""


def click_add_variant(driver, fsn: str, timeout: float = 30) -> None:
    """Use main_ui_themed's wait, scroll, native click, and JS fallback pattern."""
    fsn = normalize_fsn(fsn)
    selector = f'a.addVariantModalLink[data-productid="{fsn}"]'

    def find_clickable(browser):
        for link in browser.find_elements(By.CSS_SELECTOR, selector):
            try:
                if (
                    link.is_displayed()
                    and link.is_enabled()
                    and "disabled" not in (link.get_attribute("class") or "").split()
                    and link.get_attribute("aria-disabled") != "true"
                    and " ".join(link.text.split()).upper() == "ADD VARIANT"
                ):
                    return link
            except StaleElementReferenceException:
                continue
        return False

    link = WebDriverWait(driver, timeout).until(find_clickable)
    driver.execute_script(
        "arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});",
        link,
    )
    try:
        link.click()
    except WebDriverException:
        driver.execute_script("arguments[0].click();", link)


def read_brand_sizes(driver, timeout: float = 30) -> list[str]:
    """Read size buttons only within the visible Brand Size attribute section."""
    section_xpath = (
        "//div[contains(@class,'styles__VariantAttributeSection-')]"
        "[div[contains(@class,'styles__AttributeDisplay-') and normalize-space(.)='Brand Size']]"
    )

    def find_sizes(browser):
        for section in browser.find_elements(By.XPATH, section_xpath):
            try:
                if not section.is_displayed():
                    continue
                sizes = []
                for button in section.find_elements(
                    By.CSS_SELECTOR,
                    'div[class*="styles__VariantAttributeBtnsGroup-"] button[class*="styles__VariantBtn-"]',
                ):
                    if not button.is_displayed():
                        continue
                    label = " ".join(button.text.split())
                    match = re.fullmatch(r"Number\s*-\s*(.+)", label)
                    if match and match[1] not in sizes:
                        sizes.append(match[1])
                if sizes:
                    return sizes
            except StaleElementReferenceException:
                continue
        return False

    try:
        return WebDriverWait(driver, timeout).until(find_sizes)
    except TimeoutException as exc:
        raise TimeoutException(
            f"Brand Size section or its size buttons not found within {timeout:g} seconds."
        ) from exc


def click_brand_size(driver, size: str, timeout: float = 30) -> None:
    section_xpath = (
        "//div[contains(@class,'styles__VariantAttributeSection-')]"
        "[div[contains(@class,'styles__AttributeDisplay-') and normalize-space(.)='Brand Size']]"
    )

    def locate(browser):
        for section in browser.find_elements(By.XPATH, section_xpath):
            try:
                if not section.is_displayed():
                    continue
                for button in section.find_elements(By.CSS_SELECTOR, 'button[class*="styles__VariantBtn-"]'):
                    match = re.fullmatch(r"Number\s*-\s*(.+)", " ".join(button.text.split()))
                    if match and match[1] == size and button.is_displayed() and button.is_enabled():
                        return button
            except StaleElementReferenceException:
                continue
        return False

    try:
        button = WebDriverWait(driver, timeout).until(locate)
    except TimeoutException as exc:
        raise ValueError(f"Size {size} did not become clickable within {timeout:g} seconds.") from exc
    driver.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});", button)
    try:
        button.click()
    except WebDriverException:
        driver.execute_script("arguments[0].click();", button)


class VariantAlreadyExists(ValueError):
    """The selected combination is explicitly confirmed as already created."""


def detect_existing_variant(driver) -> bool:
    """Require the visible variant-status message and no usable creation action."""
    message = 'Variant already created. Select another combination.'
    try:
        # Do not interpret a message as completion if the form can still open.
        for link in driver.find_elements(By.CSS_SELECTOR, 'div.productOptions a.startSelling.listingsModalLink'):
            if (link.is_displayed() and link.is_enabled()
                    and 'disabled' not in (link.get_attribute('class') or '').split()
                    and link.get_attribute('aria-disabled') != 'true'
                    and ' '.join(link.text.split()).upper() == 'START SELLING'):
                return False
        dialogs = driver.find_elements(By.CSS_SELECTOR, '.ReactModal__Content')
        visible = [dialog for dialog in dialogs if dialog.is_displayed()]
        if len(visible) != 1:
            return False
        dialog = visible[0]
        statuses = dialog.find_elements(By.CSS_SELECTOR, '[class*="styles__VariantSelectionStatus-"]')
        if not any(status.is_displayed() and ' '.join(status.text.split()) == message for status in statuses):
            return False
        for action in dialog.find_elements(By.CSS_SELECTOR, 'button, a'):
            if (' '.join(action.text.split()).upper() in {'START SELLING', 'CREATE PRODUCT VARIANT', 'CREATE PRODUCT FEED'}
                    and action.is_displayed() and action.is_enabled()
                    and 'disabled' not in (action.get_attribute('class') or '').split()
                    and action.get_attribute('aria-disabled') != 'true'):
                return False
        return True
    except StaleElementReferenceException:
        return False


def click_start_selling(driver, timeout: float = 30) -> None:
    """Click the active product's real START SELLING link, never ALREADY SELLING."""
    selector = 'div.productOptions a.startSelling.listingsModalLink'

    def locate(browser):
        candidates = []
        for link in browser.find_elements(By.CSS_SELECTOR, selector):
            try:
                if (
                    link.is_displayed()
                    and link.is_enabled()
                    and 'disabled' not in (link.get_attribute('class') or '').split()
                    and link.get_attribute('aria-disabled') != 'true'
                    and ' '.join(link.text.split()).upper() == 'START SELLING'
                ):
                    candidates.append(link)
            except StaleElementReferenceException:
                continue
        if len(candidates) > 1:
            raise ValueError('Multiple active START SELLING links found; could not identify one product.')
        return candidates[0] if candidates else False

    try:
        link = WebDriverWait(driver, timeout).until(locate)
    except TimeoutException as exc:
        if detect_existing_variant(driver):
            raise VariantAlreadyExists('Variant already created. Select another combination.') from exc
        raise ValueError(f'START SELLING was not found or clickable within {timeout:g} seconds after selecting the size.') from exc
    driver.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});", link)
    try:
        link.click()
    except WebDriverException:
        driver.execute_script('arguments[0].click();', link)


def wait_for_latch_form(driver, timeout: float = 30) -> None:
    def visible_form(browser):
        for form in browser.find_elements(By.ID, 'latch-on-form'):
            try:
                if form.is_displayed():
                    return form
            except StaleElementReferenceException:
                continue
        return False

    try:
        WebDriverWait(driver, timeout).until(visible_form)
    except TimeoutException as exc:
        raise ValueError(f'START SELLING was clicked, but the latch-on form did not appear within {timeout:g} seconds.') from exc


@dataclass(frozen=True)
class FlowResult:
    fsn: str
    title: str
    size: str
    available_sizes: tuple[str, ...]
    filled_fields: tuple[str, ...]
    entered_sku: str = ''


def run_latchin_flow(driver, fsn: str, size: str, values: dict[str, str], progress=None) -> FlowResult:
    """One explicit browser flow; stop at the first failed step. Never submit."""
    fsn = normalize_fsn(fsn)
    _, size = row_key(fsn, size)
    if not size:
        raise ValueError("Enter the Brand Size to fill.")
    validate_values(values)
    def step(name):
        if progress is not None:progress(name)
    step('open_product')
    driver.switch_to.new_window('tab')
    deadline = time.monotonic() + OPENING_TIMEOUT
    driver.set_page_load_timeout(OPENING_TIMEOUT)
    try:
        driver.get(product_url(fsn))
    except TimeoutException:
        driver.execute_script('window.stop();')
    remaining = lambda: max(0, deadline - time.monotonic())
    step('check_add_variant')
    if not check_add_variant(driver, fsn, timeout=remaining()):
        raise OpeningTaskUnavailable('ADD VARIANT unavailable within the 20-second opening limit. Left pending.')
    step('read_product_title')
    title = read_product_title(driver, fsn, timeout=min(10, remaining())) or "Not found"
    try:
        step('click_add_variant')
        click_add_variant(driver, fsn, timeout=remaining())
    except TimeoutException as exc:
        raise OpeningTaskUnavailable('ADD VARIANT did not become clickable within the 20-second opening limit. Left pending.') from exc
    step('read_brand_sizes')
    sizes = read_brand_sizes(driver)
    if size not in sizes:
        raise ValueError(f"Size {size} not found. Available sizes: {', '.join(sizes)}")
    step('click_brand_size')
    click_brand_size(driver, size)
    step('click_start_selling')
    click_start_selling(driver)
    step('wait_for_latch_form')
    wait_for_latch_form(driver)
    step('fill_form')
    entered_sku=''
    def remember_sku(sku):
        nonlocal entered_sku
        entered_sku=sku
        step(f'sku_entered:{sku}')
    filled = fill_latchin_form(driver, values,progress=progress,on_sku_entered=remember_sku)
    return FlowResult(fsn, title, size, tuple(sizes), tuple(filled),entered_sku)


def load_profiles() -> tuple[dict[str, Path], str]:
    config = json.loads((PROJECT_ROOT / "config.json").read_text(encoding="utf-8"))
    profiles = {}
    for laptop, settings in config["laptops"].items():
        for name, value in settings["firefox_profiles"].items():
            path = Path(value).expanduser()
            profiles[f"{laptop} / {name}"] = path if path.is_absolute() else PROJECT_ROOT / path
    laptop = os.getenv("FK_LAPTOP_NAME", config["default_laptop_name"]).upper()
    name = os.getenv("FIREFOX_PROFILE", "prabhu").lower()
    name = config["shared"]["profiles"]["aliases"].get(name, name)
    preferred = f"{laptop} / {name}"
    if preferred not in profiles or not profiles[preferred].is_dir():
        available = [key for key, path in profiles.items() if path.is_dir()]
        preferred = next(
            (key for key in available if key.endswith(f" / {name}")),
            available[0] if available else next(iter(profiles)),
        )
    return profiles, preferred


def main() -> None:
    root = tk.Tk()
    root.title("LATCHIN AUTOMATION")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=20)
    frame.pack(fill="both", expand=True)
    try:
        profiles, default_profile = load_profiles()
    except (OSError, ValueError, KeyError, StopIteration) as exc:
        messagebox.showerror("LATCHIN AUTOMATION", f"Could not load Firefox profiles:\n{exc}", parent=root)
        root.destroy()
        return

    ttk.Label(frame, text="FSN").grid(row=0, column=0, sticky="w", pady=5)
    fsn_var = tk.StringVar(value=DEFAULT_FSN)
    entry = ttk.Entry(frame, textvariable=fsn_var, width=36)
    entry.grid(row=0, column=1, pady=5)
    ttk.Label(frame, text="Seller profile").grid(row=1, column=0, sticky="w", padx=(0, 12))
    profile_var = tk.StringVar(value=default_profile)
    profile_box = ttk.Combobox(frame, textvariable=profile_var, values=list(profiles), state="readonly", width=33)
    profile_box.grid(row=1, column=1, pady=5)
    ttk.Label(frame, text="Brand Size").grid(row=2, column=0, sticky="w")
    size_var = tk.StringVar(value="28")
    ttk.Entry(frame, textvariable=size_var, width=36).grid(row=2, column=1, pady=5)
    ttk.Label(frame, text="Vertical").grid(row=3, column=0, sticky="w")
    vertical_var = tk.StringVar(value="WHITE BAGGY")
    ttk.Entry(frame, textvariable=vertical_var, width=36).grid(row=3, column=1, pady=5)
    ttk.Label(frame, text="Input Excel").grid(row=4, column=0, sticky="w")
    excel_var = tk.StringVar(value=str(TEMPLATE_PATH))
    ttk.Entry(frame, textvariable=excel_var, width=36).grid(row=4, column=1, pady=5)

    def browse_excel() -> None:
        path = filedialog.askopenfilename(parent=root, title="Choose latch-on inputs", filetypes=[("Excel workbook", "*.xlsx")])
        if path:
            excel_var.set(path)

    ttk.Button(frame, text="Browse Excel", command=browse_excel).grid(row=5, column=1, sticky="e")
    demo_var = tk.BooleanVar(value="--demo" in sys.argv)
    ttk.Checkbutton(frame, text="Demo: A / 1 (no Excel)", variable=demo_var).grid(row=5, column=0, sticky="w")
    status = tk.StringVar(value="Reads the matching Excel row, opens the size, and fills the form.")
    ttk.Label(frame, textvariable=status, wraplength=400).grid(row=8, column=0, columnspan=2, pady=(12, 0))
    results = queue.Queue()
    release_browser = threading.Event()
    busy = False

    def report(kind: str, text: str) -> None:
        print(f"[{kind.upper()}] {text}", flush=True)
        results.put((kind, text))

    def worker(fsn: str, profile: Path, size: str, vertical: str, excel_path: Path, demo: bool) -> None:
        driver = None
        try:
            # Excel I/O and cache refresh happen off the Tkinter UI thread.
            values = demo_values() if demo else load_latchin_row(excel_path, vertical, size)
            print(f"Opening {fsn}, size {size}, profile {profile.name}, mode={'DEMO' if demo else 'Excel'}", flush=True)
            options = Options()
            if demo:
                options.profile = str(profile)
            else:
                options.add_argument("-profile")
                options.add_argument(str(profile))
            if os.getenv("FIREFOX_BINARY"):
                options.binary_location = os.environ["FIREFOX_BINARY"]
            service_args = {"log_output": str(PROJECT_ROOT / "run_helpers" / "latchin_firefox_latest.log")}
            if os.getenv("GECKODRIVER_PATH"):
                service_args["executable_path"] = os.environ["GECKODRIVER_PATH"]
            service = Service(**service_args)
            driver = webdriver.Firefox(options=options, service=service)
            driver.maximize_window()
            driver.set_page_load_timeout(60)
            result = run_latchin_flow(driver, fsn, size, values)
            details = f"FSN: {result.fsn}\nTitle: {result.title}\n\n"
            report("review", details + f"PASS: Size {result.size}, {len(result.filled_fields)} fields filled and verified.\n\nReview the form in Firefox. Submit has not been clicked.\nUse Close browser when finished.")
            release_browser.wait()
        except ValueError as exc:
            report("error", f"FSN: {fsn}, size {size}\n\nFAIL: {exc}")
            release_browser.wait()
        except TimeoutException:
            report("error", f"FSN: {fsn}\n\nFAIL: A page or control did not load before its timeout.\nSign in to Seller Hub if needed, then check again.")
            release_browser.wait()
        except Exception as exc:
            report("error", f"Could not check FSN {fsn}:\n{exc}\n\nIf Firefox is already using this seller profile, close that Firefox window and retry.")
            release_browser.wait()
        finally:
            try:
                if driver is not None:
                    driver.quit()
            finally:
                results.put(("done", "Ready to check another FSN."))

    def start_check() -> None:
        nonlocal busy
        if busy:
            return
        try:
            fsn = normalize_fsn(fsn_var.get())
            _, size = row_key(fsn, size_var.get())
            if not size:
                raise ValueError("Enter the Brand Size to fill.")
            excel_path = Path(excel_var.get().strip())
            profile = profiles[profile_var.get()]
            if not profile.is_dir():
                raise ValueError(f"Firefox profile folder not found:\n{profile}\n\nSelect a profile for this computer.")
        except (ValueError, OSError) as exc:
            messagebox.showerror("LATCHIN AUTOMATION", str(exc), parent=root)
            return
        busy = True
        release_browser.clear()
        button.config(state="disabled")
        status.set(f"Checking {fsn}… Sign in in Firefox if prompted.")
        threading.Thread(target=worker, args=(fsn, profile, size, vertical_var.get(), excel_path, demo_var.get()), daemon=True).start()

    def poll_results() -> None:
        nonlocal busy
        try:
            while True:
                kind, text = results.get_nowait()
                if kind == "done":
                    busy = False
                    button.config(state="normal")
                    close_browser_button.config(state="disabled")
                    status.set(text)
                else:
                    status.set(text)
                    show = {"info": messagebox.showinfo, "review": messagebox.showinfo, "warning": messagebox.showwarning, "error": messagebox.showerror}[kind]
                    if kind == "review":
                        close_browser_button.config(state="normal")
                    show("LATCHIN AUTOMATION", text, parent=root)
                    if kind != "review":
                        release_browser.set()
        except queue.Empty:
            pass
        root.after(150, poll_results)

    def close() -> None:
        if busy:
            status.set("Closing browser…")
            release_browser.set()
            root.after(150, close)
        else:
            root.destroy()

    button = ttk.Button(frame, text="Open size and fill from Excel", command=start_check)
    button.grid(row=6, column=0, columnspan=2, pady=(12, 0))
    close_browser_button = ttk.Button(frame, text="Close browser", command=release_browser.set, state="disabled")
    close_browser_button.grid(row=7, column=0, columnspan=2, pady=(6, 0))
    root.bind("<Return>", lambda event: start_check())
    root.protocol("WM_DELETE_WINDOW", close)
    entry.focus_set()
    entry.selection_range(0, tk.END)
    root.after(150, poll_results)
    if "--autorun" in sys.argv:
        root.after(300, start_check)
    root.mainloop()


if __name__ == "__main__":
    main()
