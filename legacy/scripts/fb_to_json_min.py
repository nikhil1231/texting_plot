import csv
import os
import sys
import json
import datetime
import time

path = sys.argv[1]

data = {}

def makejson(person_code):
  person_chats = {}
  total = 0

  i = 1

  filename = f"{path}/{person_code}/message_1.json"

  while os.path.exists(filename):
    with open(filename, 'r') as file:
      chat = json.load(file)
      for msg in chat['messages']:
        total += 1
        date = str(datetime.datetime.fromtimestamp(msg['timestamp_ms']/1000.0))[:10].replace('-','')
        if date in person_chats:
          person_chats[date] += 1
        else:
          person_chats[date] = 1
    i += 1
    filename = f"{path}/{person_code}/message_{i}.json"

  person_chats['total'] = total
  data[person_code[:-11]] = person_chats

with open('fb_names.json', 'r') as jsonfile:
  names = json.load(jsonfile)
  for name in names:
    makejson(name)


with open('msgs/fb_msgs.json', 'w') as jsonfile:
  json.dump(data, jsonfile)