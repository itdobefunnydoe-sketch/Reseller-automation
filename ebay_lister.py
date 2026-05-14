import asyncio
import sys
import os
import random
import json
import re
from playwright.async_api import async_playwright

PROFILE_DIR = os.path.join(os.path.dirname(__file__), "ebay_chrome_profile")


async def human_delay(min_ms=500, max_ms=1400):
    await asyncio.sleep(random.uniform(min_ms, max_ms) / 1000)


async def human_type(element, text):
    for char in text:
        await element.press(char)
        await asyncio.sleep(random.uniform(0.05, 0.18))
    await human_delay(300, 700)


async def try_select(page, attribute_name, value):
    """Click eBay's custom dropdown, type to filter, then pick the first match."""
    if not value:
        return
    try:
        btn = page.locator(f'button[name="attributes.{attribute_name}"]').first
        if await btn.count() == 0:
            btn = page.locator(f'button[aria-label="{attribute_name}"]').first
        await btn.wait_for(state="visible", timeout=5000)
        await btn.click()
        await human_delay(500, 900)

        # Type in the filter input that appears inside the dropdown
        filter_input = page.locator('input[type="text"][aria-autocomplete], input[placeholder*="search" i], input[placeholder*="filter" i]').last
        if await filter_input.count() > 0:
            await filter_input.wait_for(state="visible", timeout=3000)
            await filter_input.type(value, delay=80)
            await human_delay(500, 900)

        # Click first visible matching option
        option = page.locator(
            f'[role="option"]:has-text("{value}"), '
            f'[role="menuitem"]:has-text("{value}"), '
            f'.fake-menu-button__menu li:has-text("{value}")'
        ).first

        if await option.count() == 0:
            # Just click first available option if exact match not found
            option = page.locator('[role="option"], [role="menuitem"]').first

        await option.wait_for(state="visible", timeout=5000)
        await option.click()
        print(f"[eBay Lister] Set {attribute_name}: {value}")
        await human_delay(400, 700)
    except Exception as e:
        print(f"[eBay Lister] Could not set {attribute_name}: {e}")
        try:
            await page.keyboard.press("Escape")
            await human_delay(300, 500)
        except Exception:
            pass


async def create_ebay_draft(listing: dict):
    listing["listing_title"] = listing["listing_title"][:80]
    print("\n[eBay Lister] Starting...")

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=PROFILE_DIR,
            channel="chrome",
            headless=False,
            slow_mo=60,
            args=["--disable-blink-features=AutomationControlled", "--start-maximized"],
            no_viewport=True,
        )

        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )

        page = await context.new_page()

        print("[eBay Lister] Going to eBay listing page...")
        await page.goto("https://www.ebay.com/sl/prelist/home", wait_until="domcontentloaded")
        await human_delay(3000, 5000)

        if "signin" in page.url or "login" in page.url:
            print("[eBay Lister] Please log in to eBay. Waiting up to 3 minutes...")
            try:
                await page.wait_for_function(
                    "() => !window.location.href.includes('signin') && !window.location.href.includes('login')",
                    timeout=180000
                )
                await page.goto("https://www.ebay.com/sl/prelist/home", wait_until="domcontentloaded")
            except Exception:
                pass
            await human_delay(2000, 3000)

        # Pre-list search
        try:
            search_el = page.locator('input[placeholder*="brand, model" i], input[placeholder*="description" i], input[type="text"]').first
            await search_el.wait_for(state="visible", timeout=10000)
            await search_el.click()
            await human_delay(400, 800)
            await human_type(search_el, listing["listing_title"])
            await human_delay(500, 1000)
            search_btn = page.locator('button:has-text("Search"), input[type="submit"]').first
            await search_btn.click()
            print("[eBay Lister] Searched...")
            await human_delay(3000, 5000)
        except Exception as e:
            print(f"[eBay Lister] Pre-list search failed: {e}")

        async def handle_condition_page():
            if await page.locator('text="Select condition"').count() > 0:
                print("[eBay Lister] Selecting condition...")
                condition_map = {
                    "Excellent": "Pre-owned - Good",
                    "Good": "Pre-owned - Good",
                    "Fair": "Pre-owned - Fair",
                    "Poor": "Pre-owned - Fair",
                }
                ebay_condition = condition_map.get(listing.get("condition", "Good"), "Pre-owned - Good")
                try:
                    cond_option = page.locator(f'text="{ebay_condition}"').first
                    await cond_option.wait_for(state="visible", timeout=8000)
                    await human_delay(600, 1200)
                    await cond_option.click()
                    print(f"[eBay Lister] Condition: {ebay_condition}")
                    await human_delay(800, 1500)
                    continue_btn = page.locator('button:has-text("Continue")').first
                    await continue_btn.wait_for(state="visible", timeout=5000)
                    await continue_btn.click()
                    await human_delay(3000, 5000)
                    return True
                except Exception as e:
                    print(f"[eBay Lister] Condition error: {e}")
            return False

        await handle_condition_page()

        # Handle "Find a match" page
        await human_delay(2000, 3000)
        if "identify" in page.url or await page.locator('text="Find a match"').count() > 0:
            print("[eBay Lister] Skipping match page...")
            try:
                skip_btn = page.locator('button:has-text("Continue without match")').first
                await skip_btn.wait_for(state="visible", timeout=8000)
                await human_delay(800, 1500)
                await skip_btn.click()
                await human_delay(3000, 5000)
                await handle_condition_page()
            except Exception as e:
                print(f"[eBay Lister] Match page error: {e}")

        # Wait for listing form
        try:
            await page.wait_for_url("**/lstng**", timeout=20000)
        except Exception:
            pass
        await human_delay(3000, 5000)
        print(f"[eBay Lister] On listing form: {page.url}")

        # --- PHOTOS ---
        photo_paths = listing.get("photo_paths", [])
        if photo_paths:
            print(f"[eBay Lister] Uploading {len(photo_paths)} photos...")
            try:
                file_input = page.locator('input[type="file"]').first
                await file_input.wait_for(state="attached", timeout=10000)
                # Cap at 24 photos
                await file_input.set_input_files(photo_paths[:24])
                print("[eBay Lister] Photos uploaded.")
                await human_delay(3000, 6000)
            except Exception as e:
                print(f"[eBay Lister] Photo upload failed: {e}")

        # --- TITLE ---
        print("[eBay Lister] Filling title...")
        try:
            title_el = page.locator('input[id="title"], input[name="title"], input[aria-label*="title" i]').first
            await title_el.wait_for(state="visible", timeout=10000)
            await title_el.click()
            await human_delay(300, 600)
            # Clear existing value then type
            await title_el.triple_click()
            await human_type(title_el, listing["listing_title"])
            print("[eBay Lister] Title filled.")
        except Exception as e:
            print(f"[eBay Lister] Title error: {e}")

        await human_delay(800, 1500)

        # --- ITEM SPECIFICS (dropdowns) ---
        print("[eBay Lister] Filling item specifics...")
        await try_select(page, "Brand", listing.get("brand", ""))
        await try_select(page, "Type", listing.get("item_type", ""))
        await try_select(page, "Color", listing.get("color", ""))
        await try_select(page, "Department", listing.get("department", ""))
        await try_select(page, "Size", listing.get("size", ""))
        await try_select(page, "Style", "")  # Leave style blank — too unpredictable

        await human_delay(1000, 2000)

        # --- DESCRIPTION ---
        print("[eBay Lister] Filling description...")
        try:
            # First try eBay's AI description button
            ai_btn = page.locator('button:has-text("Use AI description"), button:has-text("AI description")').first
            if await ai_btn.count() > 0:
                await ai_btn.click()
                print("[eBay Lister] Clicked eBay AI description button.")
                await human_delay(3000, 5000)
            else:
                # Fall back to typing our description
                desc_el = page.locator(
                    'textarea[placeholder*="description" i], '
                    'textarea[aria-label*="description" i], '
                    '[contenteditable="true"]'
                ).first
                await desc_el.wait_for(state="visible", timeout=8000)
                await desc_el.click()
                await human_delay(300, 600)
                await human_type(desc_el, listing["listing_description"])
                print("[eBay Lister] Description typed.")
        except Exception as e:
            print(f"[eBay Lister] Description error: {e}")

        await human_delay(1000, 2000)

        # --- SAVE AS DRAFT ---
        print("[eBay Lister] Saving as draft...")
        try:
            draft_btn = page.locator(
                'button:has-text("Save for later"), button:has-text("Save as draft"), '
                'button:has-text("Save draft")'
            ).first
            await draft_btn.wait_for(state="visible", timeout=10000)
            await human_delay(600, 1200)
            await draft_btn.click()
            print("[eBay Lister] Saved as draft!")
        except Exception as e:
            print(f"[eBay Lister] Could not save draft: {e}")
            print("[eBay Lister] Please click 'Save as draft' manually.")

        print("\n[eBay Lister] Done. Close the browser when finished.")

        while True:
            try:
                await page.title()
                await asyncio.sleep(2)
            except Exception:
                break

        await context.close()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        listing = json.loads(sys.argv[1])
    else:
        listing = {
            "listing_title": "Oakley Black Hooded Sweatshirt - Size M - Casual",
            "listing_description": "Stay stylish with this Oakley black hoodie. Great condition with logo details. Perfect for casual wear.",
            "condition": "Good",
            "brand": "Oakley",
            "item_type": "Sweatshirt",
            "color": "Black",
            "department": "Men",
            "size": "M",
            "photo_paths": [],
        }
    asyncio.run(create_ebay_draft(listing))
