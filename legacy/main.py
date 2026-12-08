
import scripts.df_converter as dfc
import plot

if __name__ == '__main__':
  df = dfc.create_df(ma_window=50)

  # people = ['maxhaines', 'kenonda', 'willstanistreet', 'sophiechan', 'nikeshparmar']
  # people = ['gabriellecarberry', 'ossiankeith', 'ollyspringman', 'kirachathli']
  # people = ['benschlossmanjamiearcedecknebutleradammanifouldand2others']
  # people = ['nikeshparmar', 'shamidezylva', 'ossiankeith', 'stonk']
  # people = ['ossiankeith']

  plot.plot_smooth(df, people, log=False, dark=True)
