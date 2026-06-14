{
  description = "Testing Packwiz Installer";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    jail-nix.url = "sourcehut:~alexdavid/jail.nix";
  };

  outputs =
    {
      nixpkgs,
      jail-nix,
      ...
    }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
      jail = jail-nix.lib.init pkgs;

      inherit (pkgs)
        lib
        writers
        mkShell
        fetchurl
        iptables
        openjdk25
        packwiz
        p11-kit
        python3
        ;

      packwiz-installer-jar = fetchurl rec {
        pname = "packwiz-installer-jar";
        version = "0.5.14";
        url = "https://github.com/packwiz/packwiz-installer/releases/download/v${version}/packwiz-installer.jar";
        hash = "sha256-yfZGkI00DYR3OUipp9mLwdriUNNeEBbcbiuEWXYLVZg=";
      };
      packwiz-installer-bootstrap-jar = fetchurl rec {
        pname = "packwiz-installer-bootstrap-jar";
        version = "0.0.3";
        url = "https://github.com/packwiz/packwiz-installer-bootstrap/releases/download/v${version}/packwiz-installer-bootstrap.jar";
        hash = "sha256-qPuyTcYEJ46X9GiOgtPZGjGLmO/AjV2/y8vKtkQ9EWw=";
      };

      pythonPkgs =
        pypkgs: with pypkgs; [
          mitmproxy
          dnslib
          pytest
          pytest-xdist
          filelock
          lxml
          tomlkit
        ];

      run-test = writers.writePython3Bin "run-test.py" {
        libraries = pythonPkgs;
        flakeIgnore = [ ];
        doCheck = false;
      } ./main.py;

      inherit (jail.combinators)
        add-pkg-deps
        bind-pkg
        unsafe-add-raw-args
        wrap-entry
        write-text
        ;

      wrapper = wrap-entry (entry: ''
        iptables -t nat -A OUTPUT -p tcp --dport 80 -j REDIRECT --to-port 443
        ln -s ${entry} ./run-test.py
        ./run-test.py
      '');
    in
    {
      packages.${system}.default = jail "run-test-jailed" run-test [
        wrapper
        (add-pkg-deps [
          iptables
          openjdk25
          packwiz
          p11-kit.bin
        ])
        (bind-pkg "/srv/packwiz-installer.jar" packwiz-installer-jar)
        (bind-pkg "/srv/packwiz-installer-bootstrap.jar" packwiz-installer-bootstrap-jar)
        (write-text "/etc/hosts" "127.0.0.1 localhost\n")
        (write-text "/etc/resolv.conf" "nameserver 127.0.0.1\n")
        (unsafe-add-raw-args "--uid 0")
        (unsafe-add-raw-args "--gid 0")
        (unsafe-add-raw-args "--cap-add CAP_NET_ADMIN")
        (unsafe-add-raw-args "--cap-add CAP_NET_BIND_SERVICE")
      ];

      devShells.${system}.default = mkShell {
        packages = [
          (python3.withPackages pythonPkgs)

          pkgs.isort
          pkgs.black
        ];
      };
    };
}
