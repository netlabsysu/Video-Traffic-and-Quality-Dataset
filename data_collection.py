import os
import json
import random
import re
import signal
from http.client import HTTPConnection, HTTPException
from contextlib import contextmanager
import time
import argparse
import pyautogui
import subprocess
import pandas as pd
from datetime import datetime
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import StaleElementReferenceException, NoSuchElementException, TimeoutException, WebDriverException



def network_control(num):
    """Set the capture device's download limit through an authenticated router session."""
    # Open the device's bandwidth settings in a separate window and minimize it to the taskbar.
    # These coordinates are examples. Check each position with pyautogui.position() and adjust
    # for screen resolution, display scaling, browser zoom and page layout to avoid unintended clicks.
    # This router accepts integer values in KB/s. Convert the value here if the router uses other units.
    value = str(num)

    def click_at(x, y):
        pyautogui.moveTo(x, y, duration=0.1)
        pyautogui.click()

    click_at(685, 2117)    # Restore the router window from the taskbar.
    time.sleep(0.5)        # Adjust for window switching time.
    click_at(2390, 570)    # Select the download limit field.
    pyautogui.hotkey("ctrl", "a")  # Select the previous value for replacement.
    pyautogui.typewrite(value, interval=0.05)
    click_at(2460, 450)    # Apply the change. Add a confirmation click if the router requires one.
    time.sleep(1)          # Allow time for the router to apply the change.
    click_at(665, 2140)    # Minimize the router window via the taskbar.
    time.sleep(0.5)
    pyautogui.moveTo(500, 1200, duration=0.1)  # Return the pointer to the video player.


def make_dir(path):
    folder = os.path.exists(path)
    if not folder:  # Create the directory if it does not exist.
        os.makedirs(path)


def start_tshark(interface, output_file):
    # Use the final filename only after a clean exit so interrupted captures remain identifiable.
    target = os.path.abspath(output_file)
    partial = f"{target}.{time.time_ns()}.part"
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    process = subprocess.Popen(
        ["tshark", "-i", str(interface), "-F", "pcapng", "-w", partial],
        creationflags=flags,
    )
    process.capture_paths = (partial, target)
    return process


def stop_tshark(process, timeout=15):
    """Request a clean TShark shutdown. Keep the temporary file if TShark is killed or exits with an error."""
    partial, target = process.capture_paths
    if process.poll() is not None:
        raise RuntimeError(f"TShark exited early with code {process.returncode}. Check {partial}.")
    try:
        # On Windows, send Ctrl+Break to the TShark process group without interrupting the collector.
        process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
        code = process.wait(timeout=timeout)
    except (OSError, subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        if isinstance(exc, KeyboardInterrupt):
            raise
        raise RuntimeError(f"TShark did not stop cleanly. The capture may be incomplete: {partial}") from exc
    if code != 0:
        raise RuntimeError(f"TShark exited with code {code}. Check {partial}.")
    if not os.path.isfile(partial) or os.path.getsize(partial) == 0:
        raise RuntimeError(f"TShark did not produce a valid file: {partial}")
    os.replace(partial, target)


def open_stats_for_nerd(driver, wait):
    video = wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#bilibili-player video, .bpx-player-container video")))
    wait.until(lambda d: d.execute_script("return arguments[0].readyState >= 2", video))
    if driver.execute_script("return arguments[0].paused", video):
        ActionChains(driver).move_to_element(video).click().perform()
    if not driver.find_elements(By.CSS_SELECTOR, ".info-data"):
        ActionChains(driver).context_click(video).perform()
        menu = "//*[contains(@class,'bpx-player-contextmenu')]//*[normalize-space(.)='视频统计信息' or normalize-space(.)='Stats for Nerds']"
        wait.until(EC.element_to_be_clickable((By.XPATH, menu))).click()
    wait.until(lambda d: d.execute_script("""
        return [...document.querySelectorAll('span')].some(e => e.textContent.trim() === 'Resolution:' &&
            e.nextElementSibling?.textContent.includes('@'))
    """))


def bilibili_quality_label(text):
    label = re.sub(r"\s+", "", text.lower()).replace("大会员", "").replace("登录即享", "")
    if label.startswith(("自动", "auto")):
        return "auto"
    if label in ("4k", "4k超高清", "4k超清", "2160p"):
        return "2160p"
    if label in ("1080p60", "1080p60帧", "1080p60fps"):
        return "1080p60"
    if label in ("1080p+", "1080p高码率", "1080p+高码率"):
        return "1080p+"
    match = re.fullmatch(r"(\d{3,4}p)(?:准高清|高清|标清|流畅|超清)?", label)
    return match.group(1) if match else None


def resolution_select_bilibili(driver, wait, cur_res="480P"):
    target = bilibili_quality_label(cur_res)
    if not target:
        print(f"Unknown Bilibili quality option: {cur_res}")
        return False
    root = ".bpx-player-ctrl-quality"
    selector = root + "-menu-item"
    video = wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, ".bpx-player-container video, .bpx-player-video-wrap video, #bilibili-player video")))

    def item_label(el):
        if el.get_attribute("textContent").strip().startswith("自动"):
            return "auto"
        # Read only the quality label to exclude membership, sign-in and trial badges.
        name = el.find_element(By.CSS_SELECTOR, ".bpx-player-ctrl-quality-text")
        return bilibili_quality_label(name.get_attribute("textContent"))

    def available(d):
        choices = {}
        for el in d.find_elements(By.CSS_SELECTOR, selector):
            if el.is_displayed():
                key = item_label(el)
                if key:
                    choices[key] = el
        return choices if len(choices) > 1 else False

    def selected(d):
        # Match the full label because Auto may include the current resolution in parentheses.
        active = d.find_elements(By.CSS_SELECTOR, selector + ".bpx-state-active")
        if not active:
            active = d.find_elements(By.CSS_SELECTOR, selector + "[aria-selected=true]")
        return any(item_label(el) == target and "试用中" not in el.get_attribute("textContent")
                   for el in active)

    poll = WebDriverWait(driver, 20, poll_frequency=0.3, ignored_exceptions=(StaleElementReferenceException,))
    try:
        # Move the pointer and locate the menu again if the controls disappear after switching quality.
        def reveal(d):
            ActionChains(d).move_to_element(video).move_by_offset(12, 0).perform()
            btn = EC.element_to_be_clickable((By.CSS_SELECTOR, root))(d)
            if not btn:
                return False
            ActionChains(d).move_to_element(btn).pause(0.4).perform()
            return available(d)

        choices = poll.until(reveal)
        print(f"Bilibili requested quality: {target}. Available options: {list(choices)}")
        if target not in choices:
            print(f"This video does not offer {target}.")
            return False
        if any(tag in choices[target].text for tag in ("登录即享", "试用中")):
            print(f"Skipping {target} because it requires sign-in or is available only as a limited trial.")
            return False
        if not selected(driver):
            choices[target].click()
        return poll.until(selected)
    except TimeoutException:
        print(f"Could not confirm {target}. Check menu loading and VIP access.")
        return False
    finally:
        ActionChains(driver).move_to_element(video).perform()


def stats_bilibili(driver, cur_url, stats_file, pcap_file, interface, cur_res="4K", count=0, *, sample_seconds=None):
    tshark_process = start_tshark(interface, pcap_file) if pcap_file is not None else None
    output = pd.DataFrame()

    try:
        driver.get(cur_url)
        wait = WebDriverWait(driver, 20)  # Wait up to 20 seconds.

        wait.until(lambda d: d.execute_script("return document.querySelector('video')?.readyState >= 2"))
        if cur_res is not None and not resolution_select_bilibili(driver, wait, cur_res=cur_res):
            print(f"Skipping {cur_url} because the player did not confirm {cur_res}.")
            return False
        print(f"Select Resolution {cur_res}" if cur_res else "Keeping the current playback quality.")

        open_stats_for_nerd(driver, wait)
        started = time.monotonic()
        while sample_seconds is None or time.monotonic() - started < sample_seconds:
            stats_script = '''
                var resolution = document.evaluate('//span[text()="Resolution:"]/following-sibling::span', document, null, XPathResult.STRING_TYPE, null).stringValue;
                var video_datarate = document.evaluate('//span[text()="Video DataRate:"]/following-sibling::span', document, null, XPathResult.STRING_TYPE, null).stringValue;
                var audio_datarate = document.evaluate('//span[text()="Audio DataRate:"]/following-sibling::span', document, null, XPathResult.STRING_TYPE, null).stringValue;
                var segments = document.evaluate('//span[text()="Segments:"]/following-sibling::span', document, null, XPathResult.STRING_TYPE, null).stringValue;
                var dropped_frames = document.evaluate('//span[text()="Dropped Frames:"]/following-sibling::span', document, null, XPathResult.STRING_TYPE, null).stringValue;
                var video_host = document.evaluate('//span[text()="Video Host:"]/following-sibling::span', document, null, XPathResult.STRING_TYPE, null).stringValue;
                var audio_host = document.evaluate('//span[text()="Audio Host:"]/following-sibling::span', document, null, XPathResult.STRING_TYPE, null).stringValue;
                var video_speed = document.evaluate('//span[text()="Video Speed:"]/following-sibling::span[@class="info-data"]', document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue.textContent;
                var audio_speed = document.evaluate('//span[text()="Audio Speed:"]/following-sibling::span[@class="info-data"]', document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue.textContent;
                var network_activity = document.evaluate('//span[text()="Network Activity:"]/following-sibling::span[@class="info-data"]', document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue.textContent;
                // var current_time = document.evaluate('//span[@class="bpx-player-ctrl-time-current"]', document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue.textContent;
                // var duration = document.evaluate('//span[@class="bpx-player-ctrl-time-duration"]', document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue.textContent;
                var current_time;
                var duration_temp;
                var currentDate = new Date();
                var formattedDate = currentDate.toLocaleString();
                var milliseconds = currentDate.getMilliseconds().toString().padStart(3, '0');
                var timestamp = formattedDate + '.' + milliseconds;
                var bvid = location.pathname.split('/').find(part => part.startsWith('BV'))
                    || new URLSearchParams(location.search).get("bvid");
                var video = document.querySelector('video');// Get the video element.
                if (video) {
                    var buffered = video.buffered;
                    current_time = video.currentTime;
                    duration_temp = video.duration;

                    if (buffered.length > 0) {// Check for buffered ranges.
                        for (var i = 0; i < buffered.length; i++) {// Find the buffered range containing the current playback time.
                            if (buffered.start(i) <= current_time && buffered.end(i) >= current_time) {
                                var buffer = buffered.end(i) - current_time;
                                break;
                            }
                        }
                    }
                };

                var result = [
                    timestamp, bvid, video_host, audio_host, resolution, video_datarate, audio_datarate, segments, 
                    dropped_frames, video_speed, audio_speed, network_activity, current_time, duration_temp, buffer
                ];

                return result;
            '''
            result = driver.execute_script(stats_script)
            bilibili_id = result[1]
            current_time, duration = result[12], result[13]
            ending = driver.find_elements(By.CSS_SELECTOR, ".bpx-player-ending-content")
            if ending:
                print("Video ended")
                break

            cur_timestamp = result[0]
            formatted_timestamp = pd.to_datetime(cur_timestamp).strftime('%Y-%m-%d %H:%M:%S.%f')
            resolution_list = result[4].split('@')
            resolution, fps = resolution_list[0], resolution_list[1]
            segments_list = result[7].split(' / ')
            current_segment, played_segment = segments_list[0], segments_list[1]
            frame_list = result[8].split(' / ')
            dropped_frame, played_frame = frame_list[0], frame_list[1]
            stat_row = pd.DataFrame({
                'Timestamp': formatted_timestamp, 'VideoId': bilibili_id, 'VideoHost': result[2],
                'AudioHost': result[3],
                'Resolution': resolution, 'Fps': fps, 'VideoDataRate': result[5], 'AudioDataRate': result[6],
                'CurrentSegment': current_segment, 'PlayedSegment': played_segment, 'DroppedFrames': dropped_frame,
                'PlayedFrames': played_frame, 'VideoSpeed': result[9], 'AudioSpeed': result[10],
                'NetworkActivity': result[11],
                'CurrentTime': current_time, 'Duration': duration, 'Buffer': result[14]
            }, index=[0])
            output = pd.concat([output, stat_row], ignore_index=True)
            time.sleep(0.25)
    except KeyboardInterrupt:
        print("Manual interrupt detected, saving existing data...")
    except Exception as e:
        print(f"Error occurred: {e}")
        print("Saving existing data before exit...")
    finally:
        try:
            if not output.empty:
                output.to_csv(stats_file, index=False)
                print(f"Saved stats to {stats_file}")
        except Exception as e:
            print(f"Failed to save CSV: {e}")

        try:
            if tshark_process is not None:
                stop_tshark(tshark_process)
        finally:
            open_browser_settings(driver)
    return not output.empty

"""
End of the Bilibili section.
"""

def youtube_quality_label(text):
    label = " ".join(text.lower().split())
    if any(word in label for word in ("premium", "增强比特率", "增強位元率")):
        return None
    if label.startswith(("auto", "自动", "自動")):
        return "auto"
    match = re.match(r"(\d{3,4})\s*p", label)
    return match.group(1) + "p" if match else None


def resolution_select_youtube(driver, target):
    target = target.strip().lower()
    wait = WebDriverWait(driver, 20, poll_frequency=0.3, ignored_exceptions=(StaleElementReferenceException,))
    root = "#movie_player:not(.ad-showing) "
    settings = (By.CSS_SELECTOR, root + "button.ytp-settings-button")

    def items():
        return [el for el in driver.find_elements(By.CSS_SELECTOR, root + ".ytp-settings-menu .ytp-menuitem")
                if el.is_displayed()]

    def open_quality():
        wait.until(EC.element_to_be_clickable(settings)).click()
        wait.until(lambda _: next((el for el in items() if el.text.lower().startswith(
            ("quality", "画质", "畫質", "清晰度", "视频质量", "影片畫質"))), False)).click()

        def options(d):
            result = {}
            # Some loaded options may be outside the viewport while the menu scrolls or animates.
            for el in d.find_elements(By.CSS_SELECTOR, root + ".ytp-settings-menu .ytp-menuitem[aria-checked]"):
                key = youtube_quality_label(el.get_attribute("textContent"))
                if key and el.get_attribute("aria-disabled") != "true":
                    result[key] = el
            return result if "auto" in result and len(result) > 1 else False

        choices = wait.until(options)
        if target not in choices:
            try:
                choices = WebDriverWait(driver, 3, poll_frequency=0.3).until(
                    lambda d: (opts if (opts := options(d)) and target in opts else False))
            except TimeoutException:
                pass
        return choices

    wait.until(lambda d: d.find_elements(By.CSS_SELECTOR, root + "video") and
               d.execute_script("return document.querySelector('#movie_player video').readyState >= 1"))
    choices = open_quality()
    print(f"YouTube requested quality: {target}. Available options: {list(choices)}")
    if target not in choices:
        driver.find_element(*settings).click()
        return False

    # Reopen the menu to distinguish Auto (1080p) from a manually selected 1080p option.
    if choices[target].get_attribute("aria-checked") != "true":
        driver.execute_script("arguments[0].scrollIntoView({block:'nearest'})", choices[target])
        choices[target].click()
        wait.until(lambda _: not items())
        open_quality()
    # Look up the menu on each poll because the previous selection may remain visible briefly.
    def checked(_):
        return any(youtube_quality_label(el.get_attribute("textContent")) == target
                   for el in driver.find_elements(By.CSS_SELECTOR, root + ".ytp-settings-menu .ytp-menuitem[aria-checked=true]"))

    selected = wait.until(checked)
    driver.find_element(*settings).click()
    return selected


def stats_youtube(driver, video_id, stats_file, pcap_file, interface, is_res_select, target, poll_interval=0.25, *, sample_seconds=None):
    tshark_process = start_tshark(interface, pcap_file) if pcap_file is not None else None
    try:
        driver.get('https://www.youtube.com/watch?v=' + video_id)
        if is_res_select and not resolution_select_youtube(driver, target):
            print(f"Skipping {video_id} because the player did not confirm {target}.")
            return False
        return collect_youtube_stats(driver, video_id, stats_file, poll_interval, sample_seconds,
                                     retry_unstarted=not is_res_select)
    except WebDriverException as exc:
        print(f"Player interaction failed for {video_id}. Skipping {target}: {exc.msg}")
        return False
    finally:
        if tshark_process is not None:
            stop_tshark(tshark_process)
        open_browser_settings(driver)


def open_youtube_stats(driver):
    """Open the stats panel only if hidden to avoid toggling it off."""
    def visible(d):
        return any(el.is_displayed() for el in d.find_elements(
            By.CSS_SELECTOR, ".html5-video-info-panel"))

    def menu_item(d):
        for el in d.find_elements(By.CSS_SELECTOR, ".ytp-contextmenu .ytp-menuitem"):
            if not el.is_displayed():
                continue
            label = " ".join(el.text.casefold().split())
            if any(name in label for name in ("stats for nerds", "详细统计信息", "詳細統計資料", "詳細統計資訊")):
                return el
        return False

    wait = WebDriverWait(driver, 5, poll_frequency=0.25, ignored_exceptions=(StaleElementReferenceException,))
    if visible(driver):
        return
    player = WebDriverWait(driver, 30).until(EC.visibility_of_element_located((By.ID, "movie_player")))
    for attempt in range(2):
        try:
            if visible(driver):
                return
            if not menu_item(driver):
                ActionChains(driver).context_click(player).perform()
            item = wait.until(menu_item, "Could not find the YouTube Stats for Nerds menu item.")
            item.click()
            wait.until(visible, "The YouTube stats panel did not appear.")
            return
        except (TimeoutException, StaleElementReferenceException):
            if attempt:
                raise
            ActionChains(driver).send_keys(Keys.ESCAPE).perform()
            player = driver.find_element(By.ID, "movie_player")


def read_youtube_stats(driver, video_id):
    # Labels remain in English on the Chinese interface. Read the panel in one pass to avoid mixing frames or writing empty rows.
    return driver.execute_script("""
        const panel = document.querySelector('.html5-video-info-panel');
        const video = document.querySelector('#movie_player video');
        if (!panel || !panel.getClientRects().length || !video) return null;
        const rows = Array.from(panel.querySelectorAll('div'));
        function field(name) {
            const label = rows.find(el => el.textContent.trim() === name);
            return label?.nextElementSibling?.textContent.trim() || '';
        }
        if (field('Video ID / sCPN').split(' / ')[0].trim() !== arguments[0]) return null;
        const values = ['Viewport / Frames', 'Current / Optimal Res', 'Connection Speed',
                        'Network Activity', 'Buffer Health'].map(field);
        if (values.some(v => !v)) return null;
        return [...values, video.currentTime, video.duration];
    """, video_id)


def collect_youtube_stats(driver, video_id, stats_file, poll_interval, sample_seconds=None, *, retry_unstarted=False):
    open_youtube_stats(driver)
    output = pd.DataFrame()

    try:
        started = None
        while started is None or sample_seconds is None or time.monotonic() - started < sample_seconds:
            try:
                state = driver.execute_script('return document.getElementById("movie_player").getPlayerState()')
            except WebDriverException:
                state = None

            if state == 0:  # Playback has ended.
                print(f'{video_id}: Playback ended.')

                break

            sample = read_youtube_stats(driver, video_id)
            if not sample:
                open_youtube_stats(driver)
                try:
                    sample = WebDriverWait(driver, 20, poll_frequency=0.25).until(
                        lambda d: read_youtube_stats(d, video_id),
                        f"Could not read complete YouTube stats for {video_id}.")
                except TimeoutException:
                    # Retry once only if playback has not started and no samples have been recorded.
                    if not (retry_unstarted and started is None and driver.execute_script("""
                        const p = document.querySelector('#movie_player');
                        return p?.getPlayerState?.() === -1 && !p.classList.contains('ad-showing')
                            && p.querySelector('.html5-video-info-panel')?.textContent.includes('empty_video');
                    """)):
                        raise
                    retry_unstarted = False
                    driver.refresh()
                    open_youtube_stats(driver)
                    continue
            if started is None:
                started = time.monotonic()
            (viewport_frames, current_optimal_res, connection_speed, network_activity,
             buffer_health, current_time, duration_time) = sample
            current_timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')
            stat_row = pd.DataFrame({
                'Timestamp': current_timestamp,
                'VideoId': video_id,
                'ViewportFrames': viewport_frames,
                'CurrentOptimalResolution': current_optimal_res,
                'ConnectionSpeed': connection_speed,
                'NetworkActivity': network_activity,
                'BufferHealth': buffer_health,
                'CurrentTime': current_time,
                'Duration': duration_time,
            }, index=[0])

            # print(f"Timestamp: {current_timestamp}")

            output = pd.concat([output, stat_row], ignore_index=True, axis=0)
            # Pause between polls. Reduce poll_interval for more frequent sampling.
            time.sleep(poll_interval)
    finally:
        if not output.empty:
            output.to_csv(stats_file, index=False)
    return not output.empty

"""
End of the YouTube section.
"""


def pause_to_play(driver):  # Resume playback if the video starts paused.
    paused = driver.execute_script("return document.querySelector('video')?.paused;")
    if paused:
        play_btn = driver.find_element(By.XPATH, '//*[@id="appMountPoint"]/div/div/div/div/div[1]/div/div/div[2]/div/div[2]/button')
        play_btn.click()


def simulate_ctrl_shift_alt_d(driver): # Press Ctrl+Shift+Alt+D to open Netflix playback statistics.
    try:
        while True:
            # body = self.driver.find_element(By.TAG_NAME, "body")
            body = driver.find_elements(By.CSS_SELECTOR, ".watch-video--player-view")
            if body:
                # Simulate the keyboard shortcut with ActionChains.
                actions = ActionChains(driver)
                actions.key_down(Keys.CONTROL)
                actions.key_down(Keys.SHIFT)
                actions.key_down(Keys.ALT)
                actions.key_down('d')
                actions.key_up('d')
                actions.key_up(Keys.ALT)
                actions.key_up(Keys.SHIFT)
                actions.key_up(Keys.CONTROL)
                actions.perform()

                print("Sent Ctrl+Shift+Alt+D key combination")
                return True
    except Exception as e:
        print(f"Sending combination key failed: {e}")
        return False


def wait_for_stats_panel(driver, timeout=10):
    """Wait for the stats panel to appear."""
    try:
        WebDriverWait(driver, timeout).until(EC.presence_of_element_located((By.CLASS_NAME, "player-info")))
        return True
    except Exception as e:
        print(f"Waiting for the statistics panel to timeout: {e}")
        return False


def extract_stats_text(driver): # Extract the stats text.
    # Try several selectors for the stats panel.
    selectors = [
        ".player-info",
        ".player-info textarea",
        ".player-info input"
    ]

    for selector in selectors:
        try:
            element = driver.find_element(By.CSS_SELECTOR, selector)
            if element.tag_name == "textarea" or element.tag_name == "input":
                stats_text = element.get_attribute("value")
            else:
                stats_text = element.text

            if stats_text and len(stats_text) > 10:  # Ignore empty or very short results.
                return stats_text
        except:
            continue

    # Fall back to JavaScript if the selectors fail.
    stats_text = driver.execute_script("""
        var elements = document.getElementsByClassName('player-info');
        if (elements.length > 0) {
            var textareas = elements[0].getElementsByTagName('textarea');
            if (textareas.length > 0) {
                return textareas[0].value;
            }
            var inputs = elements[0].getElementsByTagName('input');
            if (inputs.length > 0) {
                return inputs[0].value;
            }
            return elements[0].innerText;
        }
        return null;
    """)

    return stats_text if stats_text else None


def parse_stats_data(driver, stats_text, timestamp):    # Parse the stats text into structured data.
    if not stats_text:
        return None

    # Initialize the record using the field mapping below.
    stats_entry = {"Timestamp": timestamp}

    # Map Netflix labels to output fields.
    netflix_keys = {
        "Version": "Version", "UserAgent": "UserAgent",

        "MovieId": "MovieId", "PackageId": "PackageId", "Position": "Position", "Duration": "Duration",
        "Volume": "Volume", "Segment": "Segment", "Segment Position": "SegmentPosition",

        "Player state": "PlayerState", "Buffering state": "BufferingState", "Rendering state": "RenderingState",
        "Playing bitrate (a/v)": "PlayingBitrateAV",
        "Playing/Buffering vmaf": "PlayingBufferingVmaf",
        "Buffering bitrate (a/v)": "BufferingBitrateAV",
        "Buffer size in Bytes (a/v)": "BufferSizeBytesAV",
        "Buffer size in Bytes": "BufferSizeBytes",
        "Buffer size in Seconds (a/v)": "BufferSizeSecondsAV",
        "Downloadables (a/v)": "DownloadablesAV",
        "Current CDN (a/v)": "CurrentCdnAV",
        "Audio Track": "AudioTrack", "Audio Tags": "AudioTags",
        "Video Track": "VideoTrack", "Video Tags": "VideoTags",
        "Timed Text Track": "TimedTextTrack",

        "Framerate": "Fps",
        "Current Dropped Frames": "CurrentDroppedFrames",
        "Total Frames": "TotalFrames", "Total Dropped Frames": "TotalDroppedFrames",
        "Total Corrupted Frames": "TotalCorruptedFrames",
        "Main Thread stall/sec": "MainThreadStallPerSecond",
        "KeySystem": "KeySystem", "KeyStatus": "KeyStatus",
        "VideoDiag": "VideoDiag", "Throughput": "Throughput",
        "HDR support": "HdrSupport" ,"isPlaying": "IsPlaying"
    }

    # Parse the text one line at a time.
    lines = stats_text.split('\n')
    for line in lines:
        line = line.strip()
        if not line:
            continue

        for key in netflix_keys:
            if line.startswith(key + ": "):
                value = line[len(key) + 2:].strip()
                stats_entry[netflix_keys[key]] = value
                break

    # Include playback status if enabled.
    # stats_entry["IsPlaying"] = check_playing_status(driver)

    return stats_entry if len(stats_entry) > 1 else None


def collect_single_stats(driver):
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')
    # Extract the stats text.
    stats_text = extract_stats_text(driver)
    if not stats_text:
        print("Could not read the stats text.")
        return False, None, timestamp

    # Parse the stats.
    stats_entry = parse_stats_data(driver, stats_text, timestamp)
    if stats_entry:
        return True, stats_entry, timestamp

    return False, None, timestamp


def ending_check(driver):
    ending = driver.find_elements(By.CSS_SELECTOR, ".default-ltr-iqcdef-cache-1ez4rzs.hasLabel")
    if ending:
        return True
    ending1 = driver.find_elements(By.CSS_SELECTOR, ".PromotedVideo")
    if ending1:
        return True
    return False


def continuous_collection(driver, interval=0.25):
    collection_count = 0
    consecutive_misses = 0
    all_stats = []

    while True:
        try:
            if ending_check(driver):
                break
            flag, stats, _ = collect_single_stats(driver)

            if flag:
                consecutive_misses = 0
                collection_count += 1
                all_stats.append(stats)
            else:
                consecutive_misses += 1
                if consecutive_misses >= 5:
                    print("Stopping collection after five consecutive failures to read valid Netflix stats.")
                    break
            time.sleep(interval)
        except Exception as e:
            print(f"abnormal termination: {repr(e)}")
            break
    print(f"Collection completed, a total of {collection_count} statistical information collected")
    return all_stats


def stats_netflix(driver, video_id, stats_file, pcap_file, interface):
    tshark_process = start_tshark(interface, pcap_file)  # Start packet capture.
    all_stats = []
    try:
        print("tshark started")
        driver.get(f"https://www.netflix.com/watch/{video_id}")
        WebDriverWait(driver, 300).until(EC.presence_of_element_located((By.CSS_SELECTOR, ".watch-video--player-view")))
        pause_to_play(driver)
        if simulate_ctrl_shift_alt_d(driver):
            if wait_for_stats_panel(driver):
                print("Open Stats for Nerds")
                # hide_stats_panel(driver)    # Hide the panel to keep the video unobstructed.
                all_stats = continuous_collection(driver)
    except Exception as e:
        print(f"abnormal termination: {repr(e)}")
    finally:
        stop_tshark(tshark_process)
    if not all_stats:
        return False
    pd.DataFrame(all_stats).to_csv(stats_file, index=False)
    return True



def parse_args():
    parser = argparse.ArgumentParser(description="Video traffic collection")
    parser.add_argument("--browser", type=str.lower, choices=("edge", "chrome"),
                        default="edge", help="Browser for collection (default: Edge, alternative: Chrome)")

    parser.add_argument(
        "--website",
        type=str,
        choices=["Bilibili", "YouTube", "Netflix"],
        default="YouTube",
        help="Target website"
    )

    parser.add_argument(
        "--interface",
        type=str,
        required=True,
        help="TShark interface number or name (see tshark -D)"
    )

    def positive_rate(value):
        rate = int(value)
        if rate <= 0:
            raise argparse.ArgumentTypeError("Bandwidth must be a positive integer in KB/s.")
        return rate

    # All rates use KB/s, with 1024 KB/s per MB/s.
    limits = parser.add_mutually_exclusive_group()
    limits.add_argument("--download_KBps", nargs=2, type=positive_rate,
                        default=(200, 30 * 1024), metavar=("MIN", "MAX"),
                        help="Randomly select a download limit for each playback (default: 200 to 30720 KB/s, inclusive).")
    limits.add_argument("--no_limit", action="store_true", help="Leave the current router settings unchanged.")
    parser.add_argument("--router_restore_KBps", type=positive_rate,
                        help="Original download limit in KB/s to restore after each playback. If omitted, the last limit remains in effect.")

    parser.add_argument(
        "--res_select",
        type=lambda x: x.lower() == "true",
        default=False,
        help="Whether to select resolution manually (true/false)"
    )

    parser.add_argument(
        "--resolutions",
        nargs="+",
        default=["2160p"],
        help="Resolution list, e.g. 2160p 1440p"
    )

    parser.add_argument(
        "--store_dir",
        type=str,
        default=os.path.join("Dataset", "init"),
        help="Directory for saving data"
    )

    args = parser.parse_args()
    if args.no_limit:
        args.download_KBps = None
        if args.router_restore_KBps:
            parser.error("--no_limit cannot be combined with --router_restore_KBps")
    if args.download_KBps:
        if args.download_KBps[0] > args.download_KBps[1]:
            parser.error("The lower bound of --download_KBps cannot exceed the upper bound.")
        if not args.router_restore_KBps:
            print("Warning: The router will keep the last download limit after collection. Restore the original setting manually.")
    return args


@contextmanager
def video_network_limit(args, pcap_path):
    """Set a random download limit before each playback and optionally restore the original limit afterward."""
    if not args.download_KBps:
        yield
        return

    download = random.randint(*args.download_KBps)
    print(f"Router download limit: {download} KB/s. Capture file: {pcap_path}")
    network_control(download)
    try:
        yield
    finally:
        # Routers differ in how they disable rate limits. A value of zero may not remove the limit.
        if args.router_restore_KBps is not None:
            network_control(args.router_restore_KBps)


def main(driver, total_args):
    cur_interface = total_args.interface
    is_res_select = total_args.res_select
    website_type = total_args.website
    resolution_lists = total_args.resolutions
    pyautogui.moveTo(500, 1200, duration=0.1)   # Move the pointer to the video player.
    store_dir = total_args.store_dir
    make_dir(store_dir)
    if website_type == "Bilibili":
        video_dict = {
            "test": ["BV14CWEzuE55", "BV1ma4y1V7Li", "BV1KmPeeCEpd"],
        }
        cur_resolution_lists = resolution_lists if is_res_select else [None]
        count = 0
        for cur_res in cur_resolution_lists:
            for cur_type, cur_video_list in video_dict.items():
                for cur_video_id in cur_video_list:
                    cur_url = f"https://www.bilibili.com/video/{cur_video_id}/"
                    cur_video_dir = os.path.join(store_dir, cur_type, cur_video_id)
                    make_dir(cur_video_dir)
                    suffix = f"_{cur_res}" if is_res_select else ""
                    stats_path = os.path.join(cur_video_dir, f"bilibili_{cur_video_id}{suffix}_stats.csv")
                    pcap_path = os.path.join(cur_video_dir, f"bilibili_{cur_video_id}{suffix}_packets.pcap")
                    if os.path.exists(stats_path) and os.path.exists(pcap_path):
                        continue
                    print(f"Start: {cur_type}-{cur_video_id}")
                    with video_network_limit(total_args, pcap_path):
                        if not stats_bilibili(driver, cur_url, stats_path, pcap_path, cur_interface, cur_res, count):
                            continue
                    print(f'save {pcap_path}')
                    count += 1
                    time.sleep(1)
    elif website_type == "YouTube":
        video_dict =  {
            "test": ["kEND8ibB7t4", "FpxwHTK0FmE", "qyriWzWC8AI"],
        }
        cur_resolution_lists = resolution_lists if is_res_select else ["Auto"]
        for cur_res in cur_resolution_lists:
            for cur_type, cur_video_list in video_dict.items():
                for cur_video_id in cur_video_list:
                    cur_video_dir = os.path.join(store_dir, cur_type, cur_video_id)
                    make_dir(cur_video_dir)
                    suffix = f"_{cur_res}" if is_res_select else ""
                    stats_path = os.path.join(cur_video_dir, f"youtube_{cur_video_id}{suffix}_stats.csv")
                    pcap_path = os.path.join(cur_video_dir, f"youtube_{cur_video_id}{suffix}_packets.pcap")
                    if os.path.exists(stats_path) and os.path.exists(pcap_path):
                        continue
                    print(f"Start: {cur_type}-{cur_video_id}")
                    with video_network_limit(total_args, pcap_path):
                        if not stats_youtube(driver, cur_video_id, stats_path, pcap_path, cur_interface, is_res_select, cur_res):
                            continue
                    print(f'save {pcap_path}')
                    time.sleep(1)  # Pause before loading the next video.
    elif website_type == "Netflix":
        video_dict = {
            "test": ["81641177", "81019323", "81019522"],  
        }
        for cur_type, cur_video_list in video_dict.items():
            for cur_video_id in cur_video_list:
                cur_video_dir = os.path.join(store_dir, cur_type, cur_video_id)
                make_dir(cur_video_dir)
                pcap_path = os.path.join(cur_video_dir, f"netflix_{cur_video_id}_packets.pcap")
                stats_path = os.path.join(cur_video_dir, f"netflix_{cur_video_id}_stats.csv")
                if os.path.exists(stats_path) and os.path.exists(pcap_path):
                    continue
                with video_network_limit(total_args, pcap_path):
                    if not stats_netflix(driver, cur_video_id, stats_path, pcap_path, cur_interface):
                        print(f"No Netflix stats were collected. Skipping {cur_video_id}.")
                        continue
                print(f'save {pcap_path}')
                time.sleep(1)  # Pause before loading the next video.


def open_browser_settings(driver):
    scheme = "edge" if driver.name.lower() in ("microsoftedge", "msedge") else "chrome"
    driver.get(f"{scheme}://settings/")


def browser_ready(browser, port):
    connection = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.request("GET", "/json/version")
        response = connection.getresponse()
        if response.status != 200:
            return False
        info = json.load(response)
        if not info.get("webSocketDebuggerUrl"):
            return False
        identity = info.get("Browser", "") + " " + info.get("User-Agent", "")
        is_edge = "Edg/" in identity or "Edge/" in identity
        if is_edge != (browser == "edge"):
            raise RuntimeError(f"Another browser is using debugging port {port}. Cannot connect to {browser}.")
        return True
    except (OSError, HTTPException, ValueError):
        return False
    finally:
        connection.close()


def connect_browser(browser="edge", timeout=20):
    # Separate ports and profile directories preserve independent browser login sessions.
    if browser == "edge":
        port = 9223
        executable = "msedge"
        profile = os.path.join(os.environ["LOCALAPPDATA"], "VideoCollection", "Edge")
        options = webdriver.EdgeOptions()
        driver_class = webdriver.Edge
    elif browser == "chrome":
        port = 9222
        executable = "chrome"
        profile = os.path.join(os.environ["LOCALAPPDATA"], "VideoCollection", "Chrome")
        options = webdriver.ChromeOptions()
        driver_class = webdriver.Chrome
    else:
        raise ValueError(f"Unsupported browser: {browser}")

    command = [
        "cmd", "/c", "start", executable, f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}", "--no-first-run"
    ]
    if not browser_ready(browser, port):
        subprocess.Popen(command)
        deadline = time.monotonic() + timeout
        while not browser_ready(browser, port):
            if time.monotonic() >= deadline:
                raise TimeoutError(f"The {browser} debugging port {port} is not ready. Check whether the port or user data directory is already in use.")
            time.sleep(0.2)

    options.add_experimental_option("debuggerAddress", f"127.0.0.1:{port}")
    return driver_class(options=options)


if __name__ == "__main__":
    args = parse_args()
    main(connect_browser(args.browser), args)
