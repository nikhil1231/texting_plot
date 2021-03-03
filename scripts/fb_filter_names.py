import csv
import os
import sys
import json

path = sys.argv[1]

arr = []

def process_person(filename):
  with open(path + '/' + filename + '/message_1.json', 'r') as file:
    chat = json.load(file)
    # Ignore group chats and short chats
    if len(chat['participants']) != 2 or os.path.getsize(path + '/' + filename + '/message_1.json') < 50000:
      return
    arr.append(filename)

# Process every contact
for f in os.listdir(path):
  if f != '.DS_Store':
    process_person(f)

with open('fb_names.json', 'w') as jsonfile:
  json.dump(arr, jsonfile)