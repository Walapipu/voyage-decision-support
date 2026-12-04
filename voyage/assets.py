"""Local, attributed visual assets. Photos are representative, not fleet identities."""
import base64
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "assets"
# In the order of the sidebar pages: Overview, AI Assistant, Voyages, Analytics, Dataset, Reports, Documents, Settings.
NAV_ICONS = ["layout-dashboard", "bot", "route", "chart-no-axes-combined", "database", "file-chart-column", "files", "settings"]


def brand_logo_uri():
    return "data:image/png;base64," + base64.b64encode((ROOT / "oceanflow-crown.png").read_bytes()).decode("ascii")


def icon_uri(name):
    return "data:image/svg+xml;base64," + base64.b64encode((ROOT / "icons" / f"{name}.svg").read_bytes()).decode("ascii")


def png_icon_uri(name):
    """A black-on-transparent PNG icon as a data URI, used as a CSS mask so it takes the theme colour."""
    return "data:image/png;base64," + base64.b64encode((ROOT / "icons" / f"{name}.png").read_bytes()).decode("ascii")


def icon_styles():
    rules = [f'.icon-swap{{mask-image:url("{png_icon_uri("swap_4305572")}");}}']
    for idx, name in enumerate(NAV_ICONS, 1):
        rules.append(f'[data-testid="stSidebar"] [role="radiogroup"]>div:nth-child({idx}) [data-testid="stRadioOption"]:before{{mask-image:url("{icon_uri(name)}");}}')
    for name in ["ship", "chart-pie", "fuel", "clock", "trending-up", "bot", "anchor", "message-circle", "x"]:
        rules.append(f'.icon-{name}{{mask-image:url("{icon_uri(name)}");}}')
    return "\n".join(rules)


def vessel_photo(vessel_id):
    number = int(vessel_id.split("-")[-1])
    return str(ROOT / "photos" / f"bulker-{(number-1)%4+1}.jpg")
