# Scope the control to world; changing the global PCH option could affect other targets.
if(PROJECT_NAME STREQUAL "opencv_world" AND CMAKE_CURRENT_SOURCE_DIR MATCHES "/modules/world$")
  cmake_language(DEFER CALL set_property TARGET opencv_world PROPERTY DISABLE_PRECOMPILE_HEADERS ON)
endif()
