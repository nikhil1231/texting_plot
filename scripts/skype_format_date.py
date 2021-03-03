import csv
import time

with open('data/skype_data.csv', 'r', encoding='utf-8') as file:
  reader = csv.reader(file)


  with open('data/skype_dates.csv', 'w', newline='', encoding='utf-8') as new_file:
    writer = csv.writer(new_file)

    next(reader)

    for row in reader:
      if row[2]:
        row[2] = time.strftime('%m/%d/%Y',  time.gmtime(int(row[2])))
      writer.writerow(row)