# This file contains the WSGI configuration required to serve up your
# web application on PythonAnywhere.
# It works by setting the variable 'application' to a WSGI handler of some
# description.

import sys
import os
from dotenv import load_dotenv

# Add your project directory to the sys.path
project_home = '/home/yourusername/mysite'
if project_home not in sys.path:
    sys.path = [project_home] + sys.path

# Load environment variables from .env file
env_path = os.path.join(project_home, '.env')
if os.path.exists(env_path):
    load_dotenv(env_path)

# Import the Flask app object and set it to 'application'
from app import app as application
