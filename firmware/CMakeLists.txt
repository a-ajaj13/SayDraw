cmake_minimum_required(VERSION 3.16)

# components/micro_ros_espidf_component is picked up automatically (fetched with: vcs import firmware/components < deps.repos)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(saydraw_firmware)
