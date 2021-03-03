import csv
import os
import sys
import json
import datetime
import time

path = './data/facebook_messenger'

data = {}

def parse_chat(filename):
  chat = []
  with open(path + '/' + filename + '/message_1.json', 'r') as file:
    json_obj = json.load(file)
    messages = json_obj['messages']
    me = json_obj['participants'][-1]['name']
    for msg in messages:
      if 'content' not in msg:
        continue
      fulldate = str(datetime.datetime.fromtimestamp(msg['timestamp_ms']/1000.0))
      date = fulldate[:10]
      time = fulldate[11:16]
      sender = 'me' if msg['sender_name'] == me else msg['sender_name']
      chat.append({
        'sender': sender,
        'date': date,
        'time': time,
        'message': msg['content']
        })
  data[filename[:-11]] = chat

def get_fb_chats():
  with open('fb_names.json', 'r') as jsonfile:
    names = json.load(jsonfile)
    for name in names:
      parse_chat(name)

    return data
