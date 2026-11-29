#!/bin/bash
# Build deps
sudo apt install -y build-essential

# Recent Rust (Ubuntu 24.04’s cargo is usually too old)
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source "$HOME/.cargo/env"

# Build and install
USER_REPOS=~/Downloads/git/kem-a
mkdir -p $USER_REPOS
if [ ! -d $USER_REPOS/appimage-thumbnailer ]; then
    git clone https://github.com/kem-a/appimage-thumbnailer.git $USER_REPOS/appimage-thumbnailer
else
    git -C $USER_REPOS/appimage-thumbnailer pull
fi
cd $USER_REPOS/appimage-thumbnailer || exit $?
make
sudo make install

# Raise Nemo’s thumbnail size limit to 1 GB
gsettings set org.nemo.preferences thumbnail-limit 1073741824

# Clear cache
rm -rf ~/.cache/thumbnails/*

echo "Maximum AppImage size for it to have thumbnails:"
gsettings get org.nemo.preferences thumbnail-limit
echo "Adjust as needed. For example, 1610612736 (1.5 GB):"
gsettings set org.nemo.preferences thumbnail-limit 1610612736

# Old attempted fixes (Not necessary. The real problem was max filesize thumbnail setting in Nemo):
#sudo rm -f /usr/share/thumbnailers/appimage-thumbnailer.thumbnailer
#sudo rm -f /usr/bin/appimage-thumbnailer
#rm -f ~/.local/share/thumbnailers/appimage-thumbnailer.thumbnailer
# Clear cache and restart Nemo
# rm -rf ~/.cache/thumbnails/*
# nemo -q
