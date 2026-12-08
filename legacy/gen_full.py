import csv
import os
import sys
import json
import datetime
import time
import re

sys.path.append('./scripts')

from whatsapp_to_json import *
from fb_to_json import *

WHATSAPP   = True
BBM     = True
SNAPCHAT   = True
FACEBOOK   = True
SKYPE     = True

data = {}


def main():
  # print get_whatsapp_chats('Nikhil')['shamidezylva'][0]
  get_fb_chats()



if __name__ == "__main__":
  main()