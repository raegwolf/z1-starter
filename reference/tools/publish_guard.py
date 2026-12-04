Import('env')  # supplied by PlatformIO


def use_game_publisher(*args, **kwargs):
    raise RuntimeError('Use publish.sh or publish.ps1 to install the game in a managed z1 game slot.')


for target in ('upload', 'uploadfs'):
    env.AddPreAction(target, use_game_publisher)
