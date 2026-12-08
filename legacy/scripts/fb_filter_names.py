import csv
import os
import sys
import json

path = sys.argv[1]

arr = []
whitelist = [
  'benschlossmanjamiearcedecknebutleradammanifouldand2others_rhubjgvw-q'
]

def process_person(person_code):
  filename = f"{path}/{person_code}/message_1.json"

  with open(filename, 'r') as file:
    chat = json.load(file)
    # Ignore group chats and short chats
    if person_code in whitelist or not (len(chat['participants']) != 2 or os.path.getsize(filename) < 50000):
      arr.append(person_code)

# Process every contact
for f in os.listdir(path):
  if f != '.DS_Store':
    process_person(f)

with open('fb_names.json', 'w') as jsonfile:
  json.dump(arr, jsonfile)