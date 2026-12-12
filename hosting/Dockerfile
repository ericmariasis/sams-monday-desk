FROM containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3@sha256:b3f81d4a530251b9ed937125599b5f9c1fbde8f9b965b1a9f2098ec1febf6197

USER root
WORKDIR /opt/crunchco-cloud
COPY hosting/configure_image.py hosting/install_module.py ./
RUN mkdir -p /data && chown irisowner:irisowner /data && python3 -B configure_image.py
COPY packages/ /opt/crunchco/packages/
COPY compose/start.py /opt/crunchco/compose/
COPY ipm/src/cls/CrunchCo/Hilltop.cls /opt/crunchco/ipm/src/cls/CrunchCo/Hilltop.cls
USER irisowner
WORKDIR /opt/irisbuild
RUN iris start IRIS quietly \
    && python3 -B /opt/crunchco-cloud/install_module.py \
    && iris stop IRIS quietly \
    && date > "${ISC_PACKAGE_INSTALLDIR}/iris.init"
USER root
RUN install -d -o irisowner -g irisowner /opt/crunchco-cloud/seed \
    && cp -p /usr/irissys/mgr/sc/data/IRIS.DAT /opt/crunchco-cloud/seed/IRIS.DAT
WORKDIR /opt/crunchco-cloud
COPY compose/ /opt/crunchco/compose/
COPY demo/Hilltop-judge.html /opt/crunchco/demo/
COPY hosting/cloud.py hosting/gateway.py hosting/upgrade.py hosting/snapshot.py ./
USER irisowner
WORKDIR /opt/irisbuild
EXPOSE 52773
HEALTHCHECK --interval=15s --timeout=8s --start-period=10m --retries=6 CMD ["python3","-B","/opt/crunchco-cloud/cloud.py","health"]
ENTRYPOINT ["/tini","--","python3","-B","/opt/crunchco-cloud/cloud.py","start"]
