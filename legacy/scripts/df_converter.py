import json
import sys
import pandas as pd

path = './msgs/total_msgs.json'

def person_to_df(name, data):
  del data['total']
  s = pd.Series(data, name=name).sort_index()
  s.index = pd.to_datetime(s.index)

  s = s.asfreq(freq='1D', fill_value=0)
  return s

def create_df(ma_window=10):
  with open(path, 'r', encoding='utf-8') as file:
    data = json.load(file)

    people = []

    for key, val in data.items():
      s = person_to_df(key, val)
      s = s.rolling(ma_window, 1).mean()
      people.append(s)

    df = pd.concat(people, axis=1).fillna(0)
    return df

if __name__ == "__main__":
  df = create_df()
  df.to_csv('main_ma.csv')
