"""Single shared Jinja2Templates instance with all custom filters registered."""
from fastapi.templating import Jinja2Templates
from utils import ist_format

templates = Jinja2Templates(directory="templates")

templates.env.filters["ist"]      = ist_format
templates.env.filters["ist_time"] = lambda dt: ist_format(dt, "%I:%M %p")
templates.env.filters["ist_date"] = lambda dt: ist_format(dt, "%d %b %Y")
