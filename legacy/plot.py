import os
import json
import numpy as np
import datetime as dt
import matplotlib.pyplot as plt
import matplotlib.dates as dates
from scipy.ndimage.filters import gaussian_filter1d
from scipy.interpolate import make_interp_spline

# people = ['gabriellecarberry', 'ossiankeith', 'shamidezylva', 'ollyspringman', 'maxhaines', 'amyjeffcoate', 'kirachathli']
# people = ['sachinvasudevan', 'hamzabreteche', 'selvinselbaraju']
# people = ['maxhaines', 'kenonda', 'willstanistreet', 'sophiechan', 'nikeshparmar']
# people = ['nikeshparmar']

# List of people to plot on the graph. Strings of Facebook usernames.
# people = []

def legacy_plot(people):
  def format_date(d):
    return d[6:] + '/' + d[4:6] + '/' + d[:4]

  with open('msgs/total_msgs.json', 'r') as file:
    messenger = json.load(file)

    for name in people:
      person = messenger[name]
      del person['total']
      points = list(zip(person.keys(), person.values()))
      points.sort(key=lambda x : x[0])
      points = list(zip(*points))
      dates = [dt.datetime.strptime(format_date(d), '%d/%m/%Y').date() for d in points[0]]

      y_smooth = gaussian_filter1d(points[1], sigma=1)

      plt.plot(dates, y_smooth, label=name)

  plt.legend()
  plt.show()

def plot(df, people, log=False, dark=False):
  if dark: plt.style.use('dark_background')
  df[people].plot()
  if log: plt.yscale('log')
  plt.ylabel('Average messages')
  plt.show()

def plot_smooth(df, people, log=False, dark=False):
  if dark: plt.style.use('dark_background')

  df = df[people]

  date_num = dates.date2num(df.index)
  date_num_smooth = np.linspace(dates.date2num(df.first_valid_index()), dates.date2num(df.last_valid_index()), 400)

  for name in people:
    spl = make_interp_spline(date_num, df[name], k=3)
    value_np_smooth = spl(date_num_smooth)

    plt.plot(dates.num2date(date_num_smooth), value_np_smooth, label=name)

  if log: plt.yscale('log')
  plt.legend()
  plt.show()
