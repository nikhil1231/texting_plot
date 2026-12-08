import os
import re

path = './data/whatsapp'

data = {}
name = ''

def parse_chat(filename):
  arr = []
  with open(path + '/' + filename, 'r') as file:
    chat = file.read()

    lines = filter(lambda x: re.compile('\d{2}/\d{2}/\d{4}').search(x), chat.split('\n'))

    chatdict = {}
    for line in lines[1:]:
      date = line[:10]
      time = line[12:17]

      try:
        i = line[17:].index(':')
      except ValueError:
        continue

      sender = line[20:17+i]
      if sender == name:
        sender = 'me'
      msg = line[19+i:]

      arr.append({
        'sender': sender,
        'date': date,
        'time': time,
        'message': msg
        })
    data[filename[:-4]] = arr

def get_whatsapp_chats(n):
  global name
  name = n
  for f in os.listdir(path):
    if '.txt' in f:
      parse_chat(f)

  return data