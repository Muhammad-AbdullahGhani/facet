"""What the container runs: the web app on port 8097. Files that are new or changed since the last start (the demo
library on the first start) are read in the background, so the page opens at once. The first start also downloads
the models (about 370 MB) into the data volume."""
from facet import config
from facet.server import serve

if __name__ == '__main__':
    print(f'Library: {", ".join(str(p) for p in config.library_dirs())}')
    print('Open http://127.0.0.1:8097 in your browser.')
    # inside the container it must listen on every interface; compose publishes the port to this computer only
    serve('0.0.0.0', 8097)
