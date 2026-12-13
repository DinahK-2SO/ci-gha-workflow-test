cmake_minimum_required(VERSION 3.20)
project(reference_probe LANGUAGES CXX)
if(NOT MSVC OR NOT CMAKE_GENERATOR MATCHES "Visual Studio")
  message(FATAL_ERROR "Use a native Visual Studio generator")
endif()
option(SPLIT_OBJECT "Give the consumer compile its own project" OFF)

set(api "${CMAKE_CURRENT_BINARY_DIR}/api.hpp")
add_custom_command(OUTPUT "${api}" COMMAND "${CMAKE_COMMAND}" -E copy
  "${CMAKE_CURRENT_SOURCE_DIR}/api.hpp.in" "${api}" DEPENDS api.hpp.in VERBATIM)
add_custom_target(generate_api DEPENDS "${api}")

add_library(producer SHARED producer.cpp)
add_dependencies(producer generate_api)
target_include_directories(producer PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
# A timing marker, deliberately identical in every arm; never score this as a build gain.
add_custom_command(TARGET producer PRE_LINK COMMAND "${CMAKE_COMMAND}" -E sleep 2 VERBATIM)

if(SPLIT_OBJECT)
  add_library(consumer_objects OBJECT consumer.cpp)
  set(compile_target consumer_objects)
  add_executable(consumer $<TARGET_OBJECTS:consumer_objects>)
else()
  add_executable(consumer consumer.cpp)
  set(compile_target consumer)
endif()
add_dependencies(${compile_target} generate_api)
target_include_directories(${compile_target} PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
target_link_libraries(consumer PRIVATE producer)
